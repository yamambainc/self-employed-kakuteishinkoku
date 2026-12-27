"""取り込んだ決算と申告情報から、所得税を計算する。"""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

import closing_contract as contract
from arithmetic import Step
from service_platform.api import Output
from service_platform.problems import Problem, conflict, unprocessable
from sqlalchemy import func, select
from taxrules import RuleMissingError

from filing.domain import income_tax as tax
from filing.store import schema
from filing.store.tax import DatabaseRules
from filing.usecase import closings, confirmations, inputs, losses
from filing.usecase.context import Context
from filing.usecase.input_types import (
    BusinessInput,
    DeductionInput,
    FamilyInput,
    FilingInput,
    OtherIncomeInput,
    PrepaymentInput,
    TaxpayerInput,
    UnpaidWithholdingInput,
)
from filing.usecase.years import YearSettings, get_year, list_years

_SALES_LINES = ("SALES", "HOME_CONSUMPTION", "OTHER_INCOME")


@dataclass(frozen=True)
class Inputs:
    """1 つの年分の申告情報を、種類ごとに分けたもの。"""

    ids: dict[str, list[str]]
    taxpayer: TaxpayerInput | None
    business: BusinessInput
    other_incomes: list[OtherIncomeInput]
    deductions: list[DeductionInput]
    family: list[FamilyInput]
    prepaid: int
    unpaid: dict[str, int]

    @staticmethod
    def of(items: Iterable[tuple[str, FilingInput]]) -> Inputs:
        ids: dict[str, list[str]] = defaultdict(list)
        found: dict[type, list[Any]] = defaultdict(list)
        for input_id, item in items:
            ids[item.type].append(input_id)
            found[type(item)].append(item)
        return Inputs(
            ids=ids,
            taxpayer=next(iter(found[TaxpayerInput]), None),
            business=next(iter(found[BusinessInput]), BusinessInput()),
            other_incomes=found[OtherIncomeInput],
            deductions=found[DeductionInput],
            family=found[FamilyInput],
            prepaid=sum(p.amount for p in found[PrepaymentInput]),
            unpaid={u.partner_ref: u.remaining_amount for u in found[UnpaidWithholdingInput]},
        )


@dataclass(frozen=True)
class Calculated:
    """1 つの年分の、計算の入力と結果。書類もここから作る。"""

    year: int
    settings: YearSettings
    closing: closings.ImportedClosing
    content: contract.ClosingContent
    inputs: Inputs
    losses: list[losses.Loss]
    data: tax.ReturnInput
    result: tax.IncomeTaxResult
    # 第二表に書く家族の、data.family の中の番号
    dependents: frozenset[int]
    # 控除の額も持つ
    specific_relatives: dict[int, int]

    @property
    def input_json(self) -> str:
        """計算と書類に使う、決算のほかの入力。"""
        i = self.inputs
        return tax.canonical_json(
            {
                "calculation": self.data,
                "settings": self.settings.model_dump(mode="json"),
                "taxpayer": i.taxpayer.model_dump(mode="json") if i.taxpayer else None,
                "business": i.business.model_dump(mode="json"),
                "other_incomes": [x.model_dump(mode="json") for x in i.other_incomes],
                "deductions": [x.model_dump(mode="json") for x in i.deductions],
                "family": [x.model_dump(mode="json") for x in i.family],
            }
        )

    @property
    def result_json(self) -> str:
        return tax.canonical_json(self.result)

    @property
    def input_hash(self) -> str:
        """決算、入力、結果のハッシュ。結果に税マスタの値が入るので、税マスタの変更でも変わる。"""
        digest = hashlib.sha256(self.closing.content_sha256.encode())
        for part in (self.input_json, self.result_json):
            digest.update(hashlib.sha256(part.encode()).digest())
        return digest.hexdigest()


def run(ctx: Context, year: int) -> Calculated:
    settings = get_year(ctx, year).settings
    found = closings.active(ctx, year)
    if found is None:
        raise conflict("closing_not_imported", "決算を取り込んでいません")
    closing, content = found
    given = Inputs.of(inputs.load(ctx, year))
    carried = _carryovers(ctx, year)
    data = _build(ctx, year, settings, content, given, carried)
    try:
        result = tax.calculate(data, DatabaseRules(ctx.connection))
    except tax.InputError as error:
        raise _invalid(year, [_problem(given, f) for f in error.findings]) from error
    except tax.UnsupportedError as error:
        raise unprocessable(
            "unsupported_condition",
            f"対応していない条件なので、計算できません。{error}",
            condition=error.code,
        ) from error
    except RuleMissingError as error:
        raise unprocessable("tax_rule_missing", f"税マスタに値がありません（{error}）") from error
    dependents, specific = tax.listed_family(data, DatabaseRules(ctx.connection))
    return Calculated(
        year, settings, closing, content, given, carried, data, result, dependents, specific
    )


def _invalid(year: int, problems: list[tuple[str, str]]) -> Problem:
    return unprocessable(
        "filing_input_invalid", f"{year} 年分の申告情報が足りないか、食い違っています", problems
    )


_PLACES = {
    "other_income": "OTHER_INCOME",
    "family_member": "FAMILY",
    "family_employee": "FAMILY",
    "family_employee_months": "FAMILY",
}


def _problem(given: Inputs, finding: tax.Finding) -> tuple[str, str]:
    """誤りの場所。行のあるものは /filing-inputs/<ID> とする。"""
    kind = _PLACES.get(finding.code)
    if kind and finding.index is not None:
        return f"/filing-inputs/{given.ids[kind][finding.index]}", finding.message
    return f"/{finding.code.replace('.', '/')}", finding.message


def _build(
    ctx: Context,
    year: int,
    settings: YearSettings,
    content: contract.ClosingContent,
    given: Inputs,
    carried: list[losses.Loss],
) -> tax.ReturnInput:
    problems = []
    if given.taxpayer is None:
        problems.append(("/taxpayer", "申告する人の氏名、住所、生年月日を入力してください"))
    problems += [
        (f"/filing-inputs/{input_id}", f"{m.name} さんの合計所得金額を入力してください")
        for input_id, m in zip(given.ids["FAMILY"], given.family, strict=True)
        if m.income_amount is None
    ]
    if problems:
        raise _invalid(year, problems)
    assert given.taxpayer is not None
    declared = {d.kind: d for d in given.deductions if d.kind in tax.Declared.__members__}
    disabled = next((d.disability for d in given.deductions if d.kind == "DISABLED"), None)
    return tax.ReturnInput(
        year=year,
        closing=_closing(content, given.unpaid),
        taxpayer=tax.Taxpayer(
            birth_date=given.taxpayer.birth_date,
            disability=tax.Disability(disabled or "NONE"),
            declared=frozenset(tax.Declared(k) for k in declared),
        ),
        electronic_books=tax.ElectronicBooks(settings.electronic_books),
        revenue_two_years_ago=_past_revenue(ctx, year, given),
        other_incomes=tuple(_other_income(x) for x in given.other_incomes),
        carryovers=tuple(x.value for x in carried),
        family=tuple(
            tax.FamilyMember(
                relation=tax.Relation(m.relation),
                birth_date=m.birth_date,
                income=m.income_amount or 0,
                disability=tax.Disability(m.disability),
                lives_together=m.lives_together,
                family_employee=m.is_family_employee,
                worked_months=m.worked_months,
                salary=m.salary_amount + m.bonus_amount,
            )
            for m in given.family
        ),
        payments=_payments(given.deductions),
        prepaid=given.prepaid,
    )


def _closing(content: contract.ClosingContent, unpaid: dict[str, int]) -> tax.Closing:
    return tax.Closing(
        return_type=tax.ReturnType(content.settings.return_type),
        revenue=closings.line_amount(content, *_SALES_LINES),
        income_before_deductions=content.income_statement.income_before_deductions_amount,
        family_salary=closings.line_amount(content, "FAMILY_EMPLOYEE_SALARIES"),
        double_entry=content.bookkeeping.is_double_entry,
        # 貸借の一致しない決算は、契約の検査で作られない
        balanced=True,
        withheld=sum(w.withheld_amount for w in content.withholdings),
        unpaid_withheld=sum(
            # 取り込み直して減ったときは、決算の額を超えない
            min(unpaid.get(w.partner_ref, w.unreceived_amount), w.unreceived_amount)
            for w in content.withholdings
        ),
    )


def _past_revenue(ctx: Context, year: int, given: Inputs) -> int | None:
    """前々年分の収入。入力が無ければ、このツールで申告した前々年分から求める。"""
    if given.business.revenue_two_years_ago_amount is not None:
        return given.business.revenue_two_years_ago_amount
    if all(y.year != year - 2 for y in list_years(ctx).items):
        return None
    found = closings.active(ctx, year - 2)
    if found is None:
        return None
    past = Inputs.of(inputs.load(ctx, year - 2))
    real_estate = sum(x.revenue_amount for x in past.other_incomes if x.kind == "REAL_ESTATE")
    return max(closings.line_amount(found[1], *_SALES_LINES), real_estate)


def _other_income(x: OtherIncomeInput) -> tax.OtherIncome:
    return tax.OtherIncome(
        kind=tax.IncomeKind(f"TRANSFER_{x.term}" if x.kind == "TRANSFER" else x.kind),
        revenue=x.revenue_amount,
        expense=x.expense_amount,
        withheld=x.withheld_amount,
        unpaid_withheld=x.unpaid_withheld_amount,
        credit=tax.CreditKind(x.dividend_credit or "NONE"),
        land_loan_interest=x.land_loan_interest_amount,
        through_broker=x.is_through_broker,
    )


def _payments(items: list[DeductionInput]) -> tax.Payments:
    premiums: dict[tax.PremiumKind, int] = {}
    medical = casualty = None
    for x in items:
        if x.kind == "MEDICAL":
            medical = tax.Medical(x.amount, x.reimbursed_amount, x.is_self_medication)
        elif x.kind == "CASUALTY":
            casualty = tax.Casualty(x.amount, x.reimbursed_amount, x.disaster_related_amount)
        elif x.kind in tax.PremiumKind.__members__:
            kind = tax.PremiumKind(x.kind)
            premiums[kind] = premiums.get(kind, 0) + x.amount
    return tax.Payments(premiums, medical, casualty)


def _carryovers(ctx: Context, year: int) -> list[losses.Loss]:
    """前の年分までに差し引けずに残っている損失。

    前の年分が確定していなければ、その計算の結果から残りを求める。
    """
    y = schema.filing_year
    last = ctx.connection.execute(select(func.max(y.c.year)).where(y.c.year < year)).scalar()
    if last is None or get_year(ctx, last).state == "FINALIZED":
        return losses.registered(ctx, year)
    if closings.active_row(ctx, last) is None:
        return _merge(_carryovers(ctx, last), losses.registered(ctx, year, last))
    before = run(ctx, last)
    left = [
        losses.Loss(
            source.row_id,
            tax.LossCarryover(
                use.source.origin_year,
                use.source.kind,
                use.source.origin_return_type,
                use.remaining,
            ),
        )
        for source, use in zip(before.losses, before.result.after_carryover.uses, strict=True)
        if use.remaining
    ]
    made = [losses.Loss(None, x) for x in before.result.new_losses]
    # 前の年分の損失は計算で決まるので、その年分について登録した額は使わない
    return _merge([*left, *made], losses.registered(ctx, year, last + 1))


def _merge(first: list[losses.Loss], second: list[losses.Loss]) -> list[losses.Loss]:
    """同じ年分の同じ種類は、先の方だけを使う。"""
    known = {(x.value.origin_year, x.value.kind) for x in first}
    return [*first, *(x for x in second if (x.value.origin_year, x.value.kind) not in known)]


# 画面に示す形


class RuleSource(Output):
    code: str
    values: dict[str, int | str]
    valid_from: str
    valid_to: str
    source_title: str
    source_url: str


class CalculationStep(Output):
    formula: str
    inputs: dict[str, int | str]
    result: int
    rules: list[RuleSource]


class CalculationRow(Output):
    code: str
    name: str
    # 引く額は負にする
    amount: int
    is_total: bool
    # 内訳の行か。合計の行の前に置く
    is_detail: bool
    steps: list[CalculationStep]


class Premise(Output):
    """青色申告特別控除の上限額の条件。"""

    name: str
    status: Literal["MET", "MISSING", "PREMISE"]
    # 足りない条件をすべて満たしたときの上限額
    limit_amount: int | None


class LossLeft(Output):
    origin_year: int
    kind: losses.Kind
    amount: int


class FilingNotice(Output):
    code: str
    message: str


class Calculation(Output):
    closing: closings.ImportedClosing
    input_hash: str
    rows: list[CalculationRow]
    # 納める税金は正、還付される税金は負
    balance_amount: int
    blue_deduction_conditions: list[Premise]
    # 翌年に繰り越す損失
    losses_carried_forward: list[LossLeft]
    # 所得税の書類を出力できない理由。金額は計算できている
    filing_blocked: list[FilingNotice]
    # 計算は止めないが、確かめてもらうこと
    confirmations: list[FilingNotice]


_INCOMES = (
    ("real_estate", "不動産所得"),
    ("interest", "利子所得"),
    ("dividend", "配当所得"),
    ("salary", "給与所得"),
    ("public_pension", "雑所得（公的年金等）"),
    ("misc_business", "雑所得（業務）"),
    ("misc_other", "雑所得（その他）"),
)
_SEPARATE = (
    ("general_stock", "一般株式等の譲渡"),
    ("listed_stock", "上場株式等の譲渡"),
    ("listed_dividend", "上場株式等の配当"),
    ("futures", "先物取引"),
)
_DEDUCTIONS = (
    ("social_insurance", "社会保険料控除"),
    ("mutual_aid", "小規模企業共済等掛金控除"),
    ("life_insurance", "生命保険料控除"),
    ("earthquake_insurance", "地震保険料控除"),
    ("widow_or_single_parent", "寡婦、ひとり親控除"),
    ("student_and_disability", "勤労学生、障害者控除"),
    ("spouse", "配偶者（特別）控除"),
    ("dependent", "扶養控除"),
    ("specific_relative", "特定親族特別控除"),
    ("basic", "基礎控除"),
    ("casualty", "雑損控除"),
    ("medical", "医療費控除"),
    ("donation", "寄附金控除"),
)


def calculate(ctx: Context, year: int) -> Calculation:
    found = run(ctx, year)
    r = found.result
    return Calculation(
        closing=found.closing,
        input_hash=found.input_hash,
        rows=_rows(found),
        balance_amount=r.settlement.payable or -r.settlement.refundable,
        blue_deduction_conditions=conditions(ctx, found),
        losses_carried_forward=[
            LossLeft(origin_year=x.origin_year, kind=x.kind.value, amount=amount)
            for x, amount in (
                *((u.source, u.remaining) for u in r.after_carryover.uses if u.remaining),
                *((x, x.amount) for x in r.new_losses),
            )
        ],
        filing_blocked=blocked(ctx, found),
        confirmations=[FilingNotice(code=c.code, message=c.message) for c in r.confirmations],
    )


def confirmations_of(ctx: Context, year: int) -> confirmations.ConfirmationList:
    """その年分で答える確認。その年に損失が生じたかは、計算できるときだけ分かる。"""
    try:
        has_new_loss = bool(run(ctx, year).result.new_losses)
    except Problem:
        has_new_loss = False
    return confirmations.list_confirmations(ctx, year, has_new_loss=has_new_loss)


def blocked(ctx: Context, found: Calculated) -> list[FilingNotice]:
    """所得税の書類を、確認用も含めて出力できない理由。"""
    items = [
        FilingNotice(code=p.code, message=f"検算に合いません：{p.message}")
        for p in found.result.problems
    ]
    for c in confirmations.list_confirmations(
        ctx, found.year, has_new_loss=bool(found.result.new_losses)
    ).items:
        if not confirmations.is_unsupported(c.code) or not c.is_blocking:
            continue
        items.append(
            FilingNotice(
                code="unsupported_items_unconfirmed"
                if c.answer is None
                else "unsupported_items_exist",
                message=f"未回答：{c.question}"
                if c.answer is None
                else f"対応していないものがあります：{c.question}",
            )
        )
    return items


def _rows(found: Calculated) -> list[CalculationRow]:
    r = found.result
    steps: dict[str, list[CalculationStep]] = defaultdict(list)
    for step in r.steps:
        steps[step.target].append(_step(step))
    rows: list[CalculationRow] = []

    def add(
        code: str,
        name: str,
        amount: int,
        *also: str,
        is_total: bool = False,
        is_detail: bool = False,
        own: CalculationStep | None = None,
    ) -> None:
        rows.append(
            CalculationRow(
                code=code,
                name=name,
                amount=amount,
                is_total=is_total,
                is_detail=is_detail,
                steps=[*(s for c in (*also, code) for s in steps[c]), *([own] if own else [])],
            )
        )

    before = found.data.closing.income_before_deductions
    figures = found.closing.figures
    add(
        "closing.income_before_deductions",
        "控除前の所得",
        before,
        own=_plain(
            "取り込んだ決算の、収入 − 経費",
            {"収入": figures.revenue_amount, "経費": figures.expense_amount},
            before,
        ),
    )
    i, n, a, d, t, s = r.incomes, r.netting, r.after_carryover, r.deductions, r.tax, r.settlement
    if found.data.closing.return_type is tax.ReturnType.BLUE:
        add(
            "incomes.blue_special_deduction",
            "青色申告特別控除",
            -(i.blue_special_deduction - i.blue_special_deduction_real_estate),
            "incomes.blue_special_deduction_limit",
        )
    elif i.white_family_deduction:
        add("incomes.white_family_deduction", "事業専従者控除", -i.white_family_deduction)
    add("incomes.business", "事業所得", i.business, is_total=True)
    kinds = {x.kind for x in found.data.other_incomes}
    for name, label in _INCOMES:
        if tax.IncomeKind(name.upper()) in kinds:
            add(f"incomes.{name}", label, getattr(i, name))
    if kinds & {
        tax.IncomeKind.TRANSFER_SHORT,
        tax.IncomeKind.TRANSFER_LONG,
        tax.IncomeKind.OCCASIONAL,
    }:
        add("netting.transfer_and_occasional", "総合譲渡、一時所得", n.transfer_and_occasional)
    if kinds:
        add("netting.total", "所得の合計（総合課税）", n.total, is_total=True)
    for name, label in _SEPARATE:
        if tax.IncomeKind(name.upper()) in kinds:
            add(f"incomes.{name}", f"{label}（分離課税）", getattr(i, name))
    for index, use in enumerate(a.uses):
        if use.used:
            add(
                f"after_carryover.uses.{index}.used",
                f"{use.source.origin_year} 年分から繰り越した損失",
                -use.used,
            )
    for name, label in _DEDUCTIONS:
        if amount := getattr(d, name):
            add(f"deductions.{name}", label, -amount, is_detail=True)
    add("deductions.total", "所得控除", -d.total)
    add("tax.taxable", "課税される所得", t.taxable, is_total=True)
    for name, label in _SEPARATE:
        if amount := getattr(t.taxable_separate, name):
            add(f"tax.taxable_separate.{name}", f"課税される所得（{label}）", amount, is_total=True)
    add(
        "tax.calculated",
        "所得税",
        t.calculated,
        "tax.comprehensive_tax",
        *(f"tax.separate_tax.{name}" for name, _ in _SEPARATE),
    )
    if t.dividend_credit:
        add("tax.dividend_credit", "配当控除", -t.dividend_credit)
    add("tax.reconstruction", "復興特別所得税", t.reconstruction)
    if t.defense:
        add("tax.defense", "防衛特別所得税", t.defense)
    closing = found.data.closing.withheld
    others = {"事業": closing, "事業のほか": s.withheld - closing}
    add(
        "settlement.withheld",
        "源泉徴収税額",
        -s.withheld,
        own=_plain("源泉徴収された所得税の合計", others, s.withheld),
    )
    if s.prepaid:
        add("settlement.prepaid", "予定納税額", -s.prepaid)
    return rows


def _plain(formula: str, given: dict[str, int], result: int) -> CalculationStep:
    return CalculationStep(formula=formula, inputs=dict(given), result=result, rules=[])


def _step(step: Step) -> CalculationStep:
    return CalculationStep(
        formula=step.formula,
        inputs=dict(step.inputs),
        result=step.result,
        rules=[
            RuleSource(
                code=x.code,
                values=dict(x.values),
                valid_from=x.valid_from.isoformat(),
                valid_to=x.valid_to.isoformat(),
                source_title=x.source_title,
                source_url=x.source_url,
            )
            for x in step.rules
        ],
    )


_CONDITIONS = {
    tax.BlueCondition.DOUBLE_ENTRY: "複式簿記で記帳している",
    tax.BlueCondition.BALANCED: "貸借対照表と損益計算書がある",
    tax.BlueCondition.ELECTRONIC_BOOKS: "優良な電子帳簿の届出をして、要件を満たして保存している",
}


def conditions(ctx: Context, found: Calculated) -> list[Premise]:
    data = found.data
    if data.closing.return_type is tax.ReturnType.WHITE:
        return []
    limits: dict[tax.BlueCondition, int] = {}
    for option in tax.blue_deduction_options(data, DatabaseRules(ctx.connection)):
        for condition in option.missing:
            limits.setdefault(condition, option.limit)
    met = {
        tax.BlueCondition.DOUBLE_ENTRY: data.closing.double_entry,
        tax.BlueCondition.BALANCED: data.closing.balanced,
        tax.BlueCondition.ELECTRONIC_BOOKS: data.electronic_books is tax.ElectronicBooks.SUPERIOR,
    }
    items = [
        Premise(
            name=name,
            status="MET" if met[condition] else "MISSING",
            limit_amount=limits.get(condition),
        )
        for condition, name in _CONDITIONS.items()
        # 満たしても額が変わらない条件は示さない
        if met[condition] or condition in limits
    ]
    premise = Premise(name="期限内に e-Tax で申告する", status="PREMISE", limit_amount=None)
    return [*items, premise]
