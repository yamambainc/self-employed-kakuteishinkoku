"""消費税の計算、納税義務の判定、方法の比較、精算の仕訳。"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from arithmetic import Step
from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from service_platform.tax_rules import RuleUse
from sqlalchemy import Row, func, select
from taxrules import RuleMissingError, TaxYear, codes

from books.domain import consumption_tax as tax
from books.store import schema
from books.store.tax import DatabaseRules, special_codes
from books.types.accounts import ReadOnlyRole
from books.types.adjustments import (
    AdjustmentPlan,
    ApplyInput,
    CalculationProblem,
    PlannedEntry,
    PlannedLine,
    Status,
)
from books.types.journal import AdjustmentType
from books.types.transactions import TransactionQuery
from books.types.values import MAX_AMOUNT
from books.types.years import FiscalYear, Settings
from books.usecase import (
    accounts,
    adjustments,
    balances,
    confirmations,
    transactions,
)
from books.usecase.context import Context
from books.usecase.tax_periods import taxable_periods
from books.usecase.years import get_year, list_years, year_closed

KIND: AdjustmentType = "CONSUMPTION_TAX"
_NATURAL = {
    "SALE": "CREDIT",
    "SALE_RETURN": "DEBIT",
    "PURCHASE": "DEBIT",
    "PURCHASE_RETURN": "CREDIT",
    "BAD_DEBT": "DEBIT",
    "BAD_DEBT_RECOVERY": "CREDIT",
}
STOP_REASONS = {
    tax.StopReason.OTHER_TAXABLE_SALES: (
        "帳簿に無い課税売上げがあります。消費税は、すべての課税売上げを合わせて計算します"
    ),
    tax.StopReason.PARTIAL_INPUT_CREDIT: (
        "仕入税額の全額を控除できない年分です（課税売上割合が 95% 未満か、課税売上高が 5 億円超）"
    ),
    tax.StopReason.TRANSITIONAL_PARTNER_LIMIT: (
        "1 人の相手からの、インボイスの無い仕入れが、経過措置の上限を超えています"
    ),
}


# 計算の入力


def _lines(ctx: Context, start: date, end: date, category: str | None) -> tuple[tax.TaxLine, ...]:
    """税区分の付いた仕訳行。category は、行に事業区分が無いときに使う。"""
    x, t = schema.posted_line, schema.tax_category
    credited = _credited_bad_debts(ctx)
    found = []
    for r in ctx.connection.execute(
        select(x, t.c.side.label("tax_side"), t.c.treatment, t.c.rate_kind)
        .join(t, t.c.code == x.c.tax_category_code)
        .where(
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            t.c.treatment != "OUT_OF_SCOPE",
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ):
        is_sale = r.tax_side in ("SALE", "SALE_RETURN") and r.treatment == "TAXABLE"
        chosen = (r.simplified_category or category) if is_sale else None
        found.append(
            tax.TaxLine(
                side=r.tax_side,
                treatment=r.treatment,
                entry_date=date.fromisoformat(r.entry_date),
                tax_date=date.fromisoformat(r.tax_date),
                gross=r.gross_amount if r.side == _NATURAL[r.tax_side] else -r.gross_amount,
                rate_kind=r.rate_kind,
                invoice_status=r.invoice_status,
                simplified_category=int(chosen.removeprefix("TYPE_")) if chosen else None,
                was_credited=r.settles_line_id is None or r.settles_line_id in credited,
                partner_key=r.partner_id,
            )
        )
    return tuple(found)


def _credited_bad_debts(ctx: Context) -> set[str]:
    """税額を控除した貸倒れの行。回収したときに、売上税額に足す。"""
    x, t = schema.posted_line, schema.tax_category
    periods = taxable_periods(ctx)
    return {
        r.id
        for r in ctx.connection.execute(
            select(x.c.id, x.c.entry_date, x.c.tax_date)
            .join(t, t.c.code == x.c.tax_category_code)
            .where(t.c.side == "BAD_DEBT", t.c.treatment == "TAXABLE")
        )
        if all(
            any(p.covers(date.fromisoformat(d)) for p in periods)
            for d in (r.entry_date, r.tax_date)
        )
    }


def _past_sales(ctx: Context, start: date, end: date) -> int | None:
    """帳簿から求めた、過去の期間の課税売上高。帳簿で分からなければ None。"""
    year = next((y for y in list_years(ctx).items if y.year == start.year), None)
    if year is None or (year.book_start_date > start and not year.is_opening_year):
        return None
    if confirmations.answer(ctx, start.year, "OTHER_TAXABLE_SALES") != "NONE":
        return None
    unposted = TransactionQuery(status="unposted", date_from=start, date_to=end)
    if transactions.search(ctx, unposted, None, 1).total:
        # 仕訳していない売上があると、少なく出る
        return None
    lines = _lines(ctx, start, end, None)
    return tax.taxable_sales(
        lines, tax.Period(start, end), taxable_periods(ctx), DatabaseRules(ctx.connection)
    )


@dataclass(frozen=True)
class PastSales:
    """基準期間と特定期間の課税売上高。設定の入力を優先し、無ければ帳簿から求める。"""

    base: int | None
    specified: int | None


def past_sales(ctx: Context, year: FiscalYear) -> PastSales:
    s, y = year.settings, year.year
    base, specified = s.base_period_sales_amount, s.specified_period_sales_amount
    if base is None:
        base = _past_sales(ctx, date(y - 2, 1, 1), date(y - 2, 12, 31))
    if specified is None:
        specified = _past_sales(ctx, date(y - 1, 1, 1), date(y - 1, 6, 30))
    return PastSales(base, specified)


def _liability_input(year: FiscalYear, past: PastSales) -> tax.LiabilityInput:
    s = year.settings
    return tax.LiabilityInput(
        year=year.year,
        is_registered=is_registered(s, year.year),
        has_elected=s.has_taxable_election,
        base_period_sales=past.base,
        specified_period_sales=past.specified,
        specified_period_salary=s.specified_period_salary_amount,
        is_restricted=s.is_exemption_restricted,
    )


def is_registered(settings: Settings, year: int) -> bool:
    """その年に、適格請求書発行事業者の登録を受けているか。登録日が空なら、受けているとみなす。"""
    return settings.invoice_registration_no is not None and (
        settings.invoice_registered_on is None
        or settings.invoice_registered_on <= date(year, 12, 31)
    )


def _tax_input(ctx: Context, year: FiscalYear, past: PastSales) -> tax.TaxInput:
    s = year.settings
    assert s.taxable_from is not None
    other = confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES")
    return tax.TaxInput(
        year=year.year,
        method=tax.Method(s.consumption_tax_method),
        taxable_from=s.taxable_from,
        lines=_lines(ctx, date(year.year, 1, 1), date(year.year, 12, 31), s.simplified_category),
        uses_special=s.consumption_tax_special_code is not None,
        past_taxable_periods=tuple(
            p for p in taxable_periods(ctx) if p.end < date(year.year, 1, 1)
        ),
        other_taxable_sales=tax.Answer(other) if other in ("NONE", "EXISTS") else None,
        base_period_sales=past.base,
        inventory=tuple(
            tax.InventoryAdjustment(
                cost=x.cost_amount if x.kind == "OPENING" else -x.cost_amount,
                rate_kind=x.rate_kind,
                purchased_on=x.purchased_on,
                is_transitional=x.is_transitional,
            )
            for x in list_inventory(ctx, year.year).items
        ),
        interim_national=s.interim_national_amount or 0,
        interim_local=s.interim_local_amount or 0,
    )


# 計算


@dataclass(frozen=True)
class Outcome:
    """課税事業者の年分の計算。result か、計算できない理由の、どちらかがある。"""

    result: tax.TaxResult | None
    # 計算を止める条件。精算の仕訳は、利用者が登録する
    stopped: tuple[str, ...] = ()
    # 入力の不足。直せば計算できる
    errors: tuple[str, ...] = ()
    # 利用者への確認に答えていないだけか
    is_unanswered: bool = False


def calculate(ctx: Context, year: FiscalYear) -> Outcome | None:
    """免税の年分では None。"""
    if year.settings.consumption_tax_method == "EXEMPT":
        return None
    if confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES") is None:
        question = confirmations.QUESTIONS["OTHER_TAXABLE_SALES"]
        return Outcome(None, errors=(f"設定の「{question}」に答えてください",), is_unanswered=True)
    try:
        data = _tax_input(ctx, year, past_sales(ctx, year))
        result = tax.calculate(data, DatabaseRules(ctx.connection))
    except tax.ConsumptionTaxInputError as error:
        return Outcome(None, errors=(_INPUT_ERRORS.get(error.code, str(error)),))
    except RuleMissingError as error:
        return Outcome(None, errors=(f"税マスタに値がありません（{error}）",))
    if isinstance(result, tax.Stopped):
        return Outcome(None, stopped=tuple(STOP_REASONS[r] for r in result.reasons))
    return Outcome(result)


_INPUT_ERRORS = {
    "simplified_category": "簡易課税の事業区分を、年分の設定で選んでください",
}


# 精算の仕訳


def interim_paid(ctx: Context, year: FiscalYear) -> int:
    """その年分の帳簿の、中間納付の額。"""
    is_excluded = year.settings.tax_accounting == "EXCLUDED"
    role: ReadOnlyRole = "INTERIM_TAX_ASSET" if is_excluded else "INTERIM_TAX_EXPENSE"
    return _balance(ctx, year.year, role)


def _balance(ctx: Context, year: int, role: ReadOnlyRole) -> int:
    """精算の仕訳の前の、その年の動き。借方を正とする。"""
    x, e = schema.posted_line, schema.journal_entry
    original = e.alias()
    account = accounts.role_account(ctx, role).code
    is_settlement = func.coalesce(original.c.adjustment_type, e.c.adjustment_type).is_(KIND)
    total = ctx.connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0))
        .join(e, e.c.id == x.c.entry_id)
        .outerjoin(original, original.c.id == e.c.reverses_entry_id)
        .where(x.c.year == year, x.c.account_code == account, ~func.coalesce(is_settlement, 0))
    ).scalar_one()
    return int(total)


def plan(ctx: Context, year: int) -> AdjustmentPlan:
    """精算の仕訳。計算を止めている年分では、利用者が登録した仕訳をそのまま使う。"""
    fiscal_year = get_year(ctx, year)
    outcome = calculate(ctx, fiscal_year)
    if outcome is None:
        return adjustments.plan(ctx, year, KIND, [])
    if outcome.result is None:
        problems = [
            CalculationProblem(code=code, message=message)
            for code, messages in (
                ("consumption_tax_not_calculable", outcome.errors),
                ("consumption_tax_stopped", outcome.stopped),
            )
            for message in messages
        ]
        planned = adjustments.plan(ctx, year, KIND, [], problems, basis="stopped")
        status: Status = "CURRENT" if planned.registered else "MISSING"
        if not planned.registered and fiscal_year.settings.tax_accrued_in == "NEXT_YEAR":
            status = "NONE"
        return planned.model_copy(update={"status": status})
    entries = _settlement(ctx, fiscal_year, outcome.result)
    return adjustments.plan(ctx, year, KIND, entries, basis=outcome.result.totals.annual)


def _settlement(ctx: Context, year: FiscalYear, result: tax.TaxResult) -> list[PlannedEntry]:
    s = year.settings
    if s.tax_accounting == "INCLUDED" and s.tax_accrued_in == "NEXT_YEAR":
        return []
    is_excluded = s.tax_accounting == "EXCLUDED"
    lines = tax.settlement_entry(
        result.totals,
        tax_excluded=is_excluded,
        interim_paid=interim_paid(ctx, year),
        output_tax=-_balance(ctx, year.year, "OUTPUT_TAX") if is_excluded else 0,
        input_tax=_balance(ctx, year.year, "INPUT_TAX") if is_excluded else 0,
    )
    if not lines:
        return []
    codes_by_role: dict[str, tuple[str, str | None]] = {
        # 精算の仕訳は、消費税の計算に入れない
        "TAX_EXPENSE": ("taxes_and_dues", "purchase_out_of_scope"),
        "OTHER_EXPENSE": ("miscellaneous", "purchase_out_of_scope"),
        "OTHER_INCOME": ("other_income", "sale_out_of_scope"),
        "TAX_RECEIVABLE": ("other_receivables", None),
        "TAX_PAYABLE": (accounts.role_account(ctx, "TAX_PAYABLE").code, None),
        "OUTPUT_TAX": (accounts.role_account(ctx, "OUTPUT_TAX").code, None),
        "INPUT_TAX": (accounts.role_account(ctx, "INPUT_TAX").code, None),
        "INTERIM_TAX_ASSET": (accounts.role_account(ctx, "INTERIM_TAX_ASSET").code, None),
    }
    return [
        PlannedEntry(
            key="settlement",
            entry_date=date(year.year, 12, 31),
            description=f"{year.year} 年分の消費税",
            lines=[
                PlannedLine(
                    side=x.side,
                    account_code=codes_by_role[x.role][0],
                    amount=x.amount,
                    tax_category_code=codes_by_role[x.role][1],
                    tax_date=date(year.year, 12, 31) if codes_by_role[x.role][1] else None,
                )
                for x in lines
            ],
        )
    ]


def apply(ctx: Context, year: int, data: ApplyInput) -> AdjustmentPlan:
    planned = plan(ctx, year)
    adjustments.check_hash(planned, data)
    if planned.problems:
        raise conflict(
            "consumption_tax_not_calculable",
            "消費税を計算できません",
            reasons=[p.message for p in planned.problems],
        )
    adjustments.apply(ctx, planned, KIND)
    return plan(ctx, year)


def remaining_balances(ctx: Context, year: FiscalYear) -> list[str]:
    """年分の終わりに、0 になっていない消費税の科目。税込経理では、使わない科目。"""
    current = balances.at(ctx, date(year.year, 12, 31), balances.openings(ctx)[year.year])
    roles: tuple[ReadOnlyRole, ...] = ("OUTPUT_TAX", "INPUT_TAX", "INTERIM_TAX_ASSET")
    found = [accounts.role_account(ctx, role) for role in roles]
    return [f"{a.name} {abs(current[a.code]):,} 円" for a in found if current.get(a.code)]


def _split_is_zero(ctx: Context, line: Row[Any]) -> bool:
    """控除の割合が小さく、分ける額が 0 円になる行か。分けていなくてよい。"""
    if line.invoice_status != "TRANSITIONAL":
        return False
    rules, day = DatabaseRules(ctx.connection), date.fromisoformat(line.tax_date)
    calculated = tax.split_line(line.gross_amount, line.rate_kind, day, rules).tax
    parts = tax.split_line(
        line.gross_amount,
        line.rate_kind,
        day,
        rules,
        invoice_status="TRANSITIONAL",
        # 請求書の税額を入れた行だけ、その額から求める
        stated_tax=None if line.tax_amount == calculated else line.tax_amount,
    )
    return parts.tax == 0


def unmatched_entries(ctx: Context, year: FiscalYear) -> set[str]:
    """経理方式と、消費税の行の分け方が合わない仕訳。経理方式を変えた後に残る。"""
    x, t, e = schema.posted_line, schema.tax_category, schema.journal_entry
    undone = e.alias()
    s, periods = year.settings, taxable_periods(ctx)
    is_excluded = s.tax_accounting == "EXCLUDED"
    found: set[str] = set()
    for r in ctx.connection.execute(
        select(x, t.c.rate_kind)
        .join(t, t.c.code == x.c.tax_category_code)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year.year,
            x.c.kind.in_(("NORMAL", "ADJUSTMENT")),
            undone.c.id.is_(None),
            t.c.treatment == "TAXABLE",
        )
    ):
        should = (
            is_excluded
            and s.taxable_from is not None
            and date.fromisoformat(r.entry_date) >= s.taxable_from
            and any(p.covers(date.fromisoformat(r.tax_date)) for p in periods)
            and r.invoice_status != "NONE"
            and r.tax_amount > 0
        )
        is_split = r.gross_amount != r.amount
        if is_split != should and not (should and _split_is_zero(ctx, r)):
            found.add(r.entry_id)
    return found


# 棚卸資産の調整


class InventoryInput(Input):
    # OPENING は、課税事業者になった日の前日の在庫。CLOSING は、翌年に免税になる年の期末の在庫
    kind: Literal["OPENING", "CLOSING"]
    description: str = Field(min_length=1, max_length=100)
    # 税込の取得費用
    cost_amount: int = Field(gt=0, le=MAX_AMOUNT)
    rate_kind: tax.RateKind
    purchased_on: date = Field(strict=False)
    # インボイスの無い仕入れか
    is_transitional: bool = False


class InventoryItem(InventoryInput):
    id: str


class InventoryList(Output):
    items: list[InventoryItem]


def list_inventory(ctx: Context, year: int) -> InventoryList:
    t = schema.inventory_adjustment
    names = set(InventoryItem.model_fields) - {"is_transitional"}
    return InventoryList(
        items=[
            InventoryItem(
                **{n: r._mapping[n] for n in names}, is_transitional=bool(r.is_transitional)
            )
            for r in ctx.connection.execute(select(t).where(t.c.year == year).order_by(t.c.id))
        ]
    )


def create_inventory(ctx: Context, year: int, data: InventoryInput) -> InventoryList:
    fiscal_year = get_year(ctx, year)
    if fiscal_year.state == "CLOSED":
        raise year_closed(year)
    s = fiscal_year.settings
    if s.consumption_tax_method != "STANDARD" or s.consumption_tax_special_code:
        raise unprocessable(
            "not_allowed_by_setting", "棚卸資産の調整は、本則課税の年分だけで使います"
        )
    values = data.model_dump(mode="json") | {"is_transitional": int(data.is_transitional)}
    item_id = new_id()
    ctx.connection.execute(
        schema.inventory_adjustment.insert().values(
            id=item_id, year=year, created_at=now_utc(), actor=ctx.actor, **values
        )
    )
    ctx.audit("inventory_adjustment", item_id, "CREATE", None, values)
    return list_inventory(ctx, year)


def delete_inventory(ctx: Context, year: int, item_id: str) -> InventoryList:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    t = schema.inventory_adjustment
    removed = ctx.connection.execute(t.delete().where(t.c.id == item_id, t.c.year == year))
    if removed.rowcount == 0:
        raise not_found("棚卸資産の調整")
    ctx.audit("inventory_adjustment", item_id, "VOID", None, None)
    return list_inventory(ctx, year)


# 判定


@dataclass(frozen=True)
class Judgement:
    """設定と、過去の課税売上高からの判定。"""

    past: PastSales
    # 課税事業者か。金額が足りず、判定できなければ None
    is_taxable: bool | None
    reasons: tuple[tax.LiabilityReason, ...]
    # 設定が条件に合わない理由
    findings: tuple[str, ...]


def judge(ctx: Context, year: FiscalYear) -> Judgement:
    rules, s = DatabaseRules(ctx.connection), year.settings
    past = PastSales(s.base_period_sales_amount, s.specified_period_sales_amount)
    try:
        past = past_sales(ctx, year)
        data = _liability_input(year, past)
        liability = tax.judge_liability(data, rules)
    except RuleMissingError:
        # 税マスタに値の無い年分は、判定しない
        return Judgement(past, None, (), ())
    is_taxable, is_exempt = liability.is_taxable, s.consumption_tax_method == "EXEMPT"
    findings = []
    if is_exempt and is_taxable:
        findings.append("課税事業者になる条件に当たるのに、免税の設定です")
    if not is_exempt and is_taxable is False:
        findings.append("課税事業者になる条件に当たらないのに、課税事業者の設定です")
    if s.consumption_tax_special_code and tax.can_use_special(data, rules) is False:
        findings.append("2 割特例などは、インボイスの登録をしなければ免税だった年分だけで使えます")
    if (
        s.consumption_tax_method == "SIMPLIFIED"
        and tax.can_use_simplified(year.year, past.base, rules, has_notice=True) is False
    ):
        findings.append("基準期間の課税売上高が 5,000 万円を超えるので、簡易課税を使えません")
    return Judgement(past, is_taxable, liability.reasons, tuple(findings))


# 画面に示す形


class TaxStep(Output):
    formula: str
    inputs: dict[str, int | str]
    result: int
    rules: list[RuleUse]


class TaxTotals(Output):
    base_amount: int
    output_tax_amount: int
    deduction_amount: int
    national_amount: int
    local_amount: int
    # 中間納付を引く前の年税額。還付は負
    annual_amount: int
    interim_amount: int
    # 納める額。還付は負
    balance_amount: int


class MethodChoice(Output):
    method: Literal["STANDARD", "SIMPLIFIED"]
    is_special: bool
    # 選べるか。金額が足りず判定できなければ空
    is_available: bool | None
    annual_amount: int | None
    reasons: list[str]
    is_current: bool


class ConsumptionTax(Output):
    year: int
    status: Literal["EXEMPT", "CALCULATED", "NOT_CALCULATED"]
    # 計算できないか、止めている理由
    reasons: list[str]
    # 計算を止めていて、精算の仕訳を利用者が登録するか
    is_stopped: bool
    totals: TaxTotals | None
    steps: list[TaxStep]
    choices: list[MethodChoice]
    base_period_sales_amount: int | None
    specified_period_sales_amount: int | None
    is_taxable: bool | None
    findings: list[str]
    # 帳簿の中間納付の額
    interim_paid_amount: int


class TaxOptions(Output):
    # 免税だった人が、インボイスの登録で課税事業者になったときの特例
    special_codes: list[str]


def options(ctx: Context, year: int) -> TaxOptions:
    return TaxOptions(special_codes=sorted(special_codes(ctx.connection, year)))


class TaxStatusQuery(Input):
    """納税義務の判定に使う、利用者の答え。"""

    year: int = Field(ge=2025, le=2100, strict=False)
    # 適格請求書発行事業者の登録
    is_registered: bool = Field(default=False, strict=False)
    registered_on: date | None = Field(default=None, strict=False)
    has_taxable_election: bool = Field(default=False, strict=False)
    has_simplified_notice: bool = Field(default=False, strict=False)
    is_exemption_restricted: bool = Field(default=False, strict=False)
    base_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT, strict=False)
    specified_period_sales_amount: int | None = Field(
        default=None, ge=0, le=MAX_AMOUNT, strict=False
    )
    specified_period_salary_amount: int | None = Field(
        default=None, ge=0, le=MAX_AMOUNT, strict=False
    )


class TaxStatus(Output):
    # 課税事業者か。金額が足りず、判定できなければ空
    is_taxable: bool | None
    # 課税事業者になる理由
    reasons: list[str]
    # 答えに合う設定。判定できなければ空
    consumption_tax_method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"] | None
    taxable_from: date | None
    # その年分の特例。使えなければ空
    special_code: str | None
    # 特例を使えるか。過去の売上が足りず、判定できなければ空
    is_special_available: bool | None
    # 判定に足りない、過去の売上
    missing: list[Literal["BASE_PERIOD_SALES", "SPECIFIED_PERIOD_SALES"]]
    # 過去の課税売上高の境界額。超えると課税事業者になる
    sales_limit_amount: int


LIABILITY_REASONS = {
    tax.LiabilityReason.REGISTERED: "インボイスの登録を受けている",
    tax.LiabilityReason.ELECTED: "課税事業者選択届出書の効力がある",
    tax.LiabilityReason.BASE_PERIOD_SALES: "2 年前の売上が境界額を超える",
    tax.LiabilityReason.SPECIFIED_PERIOD_SALES: "前の年の 1〜6 月の売上と給与が境界額を超える",
    tax.LiabilityReason.RESTRICTED: "免税事業者になれない年に当たる",
}


def status(ctx: Context, q: TaxStatusQuery) -> TaxStatus:
    """最初の年分の設定を選ぶための、納税義務の判定。"""
    rules = DatabaseRules(ctx.connection)
    last_day = date(q.year, 12, 31)
    data = tax.LiabilityInput(
        year=q.year,
        is_registered=q.is_registered and (q.registered_on is None or q.registered_on <= last_day),
        has_elected=q.has_taxable_election,
        base_period_sales=q.base_period_sales_amount,
        specified_period_sales=q.specified_period_sales_amount,
        specified_period_salary=q.specified_period_salary_amount,
        is_restricted=q.is_exemption_restricted,
    )
    found = tax.judge_liability(data, rules)
    limits = rules.find(codes.CONSUMPTION_TAX_LIABILITY_LIMIT, TaxYear(q.year))
    special = tax.can_use_special(data, rules)
    method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"] | None = None
    if found.is_taxable:
        simplified = tax.can_use_simplified(
            q.year, q.base_period_sales_amount, rules, has_notice=q.has_simplified_notice
        )
        # 届出があって売上が分からないときは、届出のとおりとする
        method = "STANDARD" if simplified is False else "SIMPLIFIED"
    elif found.is_taxable is False:
        method = "EXEMPT"
    return TaxStatus(
        is_taxable=found.is_taxable,
        reasons=[LIABILITY_REASONS[r] for r in found.reasons],
        consumption_tax_method=method,
        taxable_from=_taxable_from(q, found) if found.is_taxable else None,
        special_code=None if special is False else tax.special_code(q.year, rules),
        is_special_available=special,
        missing=[r.value for r in found.unknown],
        sales_limit_amount=limits.amount("BASE_PERIOD_SALES"),
    )


def _taxable_from(q: TaxStatusQuery, found: tax.Liability) -> date:
    """登録だけで課税事業者になる年は登録日、ほかは 1 月 1 日。"""
    first = date(q.year, 1, 1)
    if found.reasons == (tax.LiabilityReason.REGISTERED,) and q.registered_on:
        return max(first, q.registered_on)
    return first


def report(ctx: Context, year: int) -> ConsumptionTax:
    fiscal_year = get_year(ctx, year)
    outcome = calculate(ctx, fiscal_year)
    judged = judge(ctx, fiscal_year)
    result = outcome.result if outcome else None
    return ConsumptionTax(
        year=year,
        status="EXEMPT" if outcome is None else "CALCULATED" if result else "NOT_CALCULATED",
        reasons=[*outcome.errors, *outcome.stopped] if outcome else [],
        is_stopped=bool(outcome and outcome.stopped),
        totals=_totals(result) if result else None,
        steps=[_step(s) for s in result.steps] if result else [],
        choices=_choices(ctx, fiscal_year, judged.past) if result else [],
        base_period_sales_amount=judged.past.base,
        specified_period_sales_amount=judged.past.specified,
        is_taxable=judged.is_taxable,
        findings=list(judged.findings),
        interim_paid_amount=interim_paid(ctx, fiscal_year) if outcome else 0,
    )


def _totals(result: tax.TaxResult) -> TaxTotals:
    t = result.totals
    return TaxTotals(
        base_amount=t.base,
        output_tax_amount=t.tax + t.excess,
        deduction_amount=t.deduction,
        national_amount=t.national - t.national_refund,
        local_amount=t.local - t.local_refund,
        annual_amount=t.annual,
        interim_amount=t.interim_national + t.interim_local,
        balance_amount=t.balance,
    )


def _step(step: Step) -> TaxStep:
    return TaxStep(
        formula=step.formula,
        inputs=dict(step.inputs),
        result=step.result,
        rules=[RuleUse.of(r) for r in step.rules],
    )


def _choices(ctx: Context, year: FiscalYear, past: PastSales) -> list[MethodChoice]:
    s = year.settings
    is_simplified = s.consumption_tax_method == "SIMPLIFIED"
    found = tax.compare(
        _tax_input(ctx, year, past),
        _liability_input(year, past),
        DatabaseRules(ctx.connection),
        # 簡易課税を選んでいる年分は、届出の効力がある
        has_simplified_notice=is_simplified,
    )
    items = []
    for x in found:
        reasons = [STOP_REASONS[r] for r in x.stopped]
        if x.available is False and x.method is tax.Method.SIMPLIFIED and not x.uses_special:
            reasons.append("前の年までに、簡易課税制度選択届出書を出す必要があります")
        if x.available is False and x.method is tax.Method.STANDARD and not x.uses_special:
            reasons.append("簡易課税の届出の効力がある間は選べません")
        items.append(
            MethodChoice(
                method=x.method.value,
                is_special=x.uses_special,
                is_available=x.available,
                annual_amount=x.annual,
                reasons=reasons,
                is_current=x.uses_special == (s.consumption_tax_special_code is not None)
                and x.method.value == s.consumption_tax_method,
            )
        )
    return items
