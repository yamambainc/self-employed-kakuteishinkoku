"""固定資産の登録、償却の計算、除却と売却。"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Self

from arithmetic import Ratio, Rounding, Step, multiply
from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.columns import OPEN_END
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found, unprocessable
from sqlalchemy import ColumnElement, Row, func, select
from taxrules import RuleMissingError

from books.domain import depreciation as calc
from books.domain.depreciation.periods import ratio_on
from books.store import schema
from books.store.tax import DatabaseRules
from books.usecase import adjustments, balances, journal, masters
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT, VoidInput
from books.usecase.years import FiscalYear, first_book_day, get_year, list_years, year_closed

KIND: Literal["DEPRECIATION"] = "DEPRECIATION"
AssetClassName = Literal[
    "BUILDING",
    "BUILDING_FIXTURES",
    "STRUCTURE",
    "MACHINERY",
    "VEHICLE",
    "TOOLS",
    "INTANGIBLE",
    "DEFERRED",
]
TreatmentName = Literal[
    "EXPENSE",
    "LUMP_SUM_3Y",
    "SMALL_ASSET_SPECIAL",
    "STRAIGHT_LINE",
    "DECLINING_BALANCE",
    "DEFERRED_EQUAL",
    "DEFERRED_OPTIONAL",
]
DisposalKind = Literal["RETIRED", "SOLD", "PRIVATE_USE"]
# 償却する資産を計上する、決算書の行
ASSET_LINES = (
    "BUILDINGS",
    "BUILDING_EQUIPMENT",
    "MACHINERY",
    "VEHICLES",
    "TOOLS",
    "ASSET_EXTRA",
)
# 売ると事業所得になる処理。ほかは譲渡所得になる
BUSINESS_INCOME_TREATMENTS = {"EXPENSE", "LUMP_SUM_3Y"}
SCHEDULE_YEARS = 60
TREATMENT_NAMES: dict[str, str] = {
    "EXPENSE": "使い始めた年の経費",
    "LUMP_SUM_3Y": "一括償却資産",
    "SMALL_ASSET_SPECIAL": "少額減価償却資産の特例",
    "STRAIGHT_LINE": "定額法",
    "DECLINING_BALANCE": "定率法",
    "DEFERRED_EQUAL": "60 か月の均等償却",
    "DEFERRED_OPTIONAL": "任意償却",
}


class UsagePeriod(Input):
    business_num: int = Field(ge=0, le=1_000_000)
    business_den: int = Field(gt=0, le=1_000_000)
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.business_num > self.business_den:
            raise ValueError("事業で使う割合は、100% までにしてください")
        if self.valid_from > self.valid_to:
            raise ValueError("適用期間の終わりが、始まりより前です")
        return self


class OptionalAmount(Input):
    """開業費の、利用者が決めた年分ごとの償却の額。"""

    year: int = Field(ge=1900, le=9999)
    amount: int = Field(ge=0, le=MAX_AMOUNT)


class AssetFields(Input):
    name: str = Field(min_length=1, max_length=100)
    quantity: int = Field(default=1, gt=0, le=1_000_000)
    account_code: str
    asset_class: AssetClassName
    acquired_on: date = Field(strict=False)
    service_started_on: date = Field(strict=False)
    acquisition_amount: int = Field(gt=0, le=MAX_AMOUNT)
    treatment: TreatmentName
    useful_life_years: int | None = Field(default=None, ge=2, le=100)
    useful_life_note: str | None = Field(default=None, max_length=400)
    # 主要な業務でない貸付け用か、使用可能期間が 1 年未満か。少額の資産の処理の判定に使う
    is_rental: bool = False
    is_short_lived: bool = False
    acquisition_entry_id: str | None = None
    # 家事用から転用した資産。転用日までの減価の額を計算し、取得の仕訳を作る
    is_converted: bool = False
    opening_year: int | None = Field(default=None, ge=1900, le=9999)
    opening_book_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    opening_revised_cost_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    # 省くと、使い始めた日から 100% とする
    usages: list[UsagePeriod] = Field(default=[], max_length=50)
    optional_amounts: list[OptionalAmount] = Field(default=[], max_length=50)


class AssetInput(AssetFields):
    pass


class DisposalInput(Input):
    kind: DisposalKind
    disposed_on: date = Field(strict=False)
    # 売却の額。除却では廃材などを売った額、家事への転用では、その時の時価
    proceeds_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 除却で受け取った保険金。消費税の対象にならない
    insurance_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 譲渡にかかった費用
    expense_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 代金を受け取り、費用を払った科目
    cash_account_code: str | None = None
    # 売却の額の、事業の分の税区分
    tax_category_code: str = "sale_taxable_standard"

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kind != "RETIRED" and self.insurance_amount:
            raise ValueError("保険金は、除却のときだけ入力できます")
        if self.kind == "PRIVATE_USE":
            if self.expense_amount:
                raise ValueError("家事への転用には、費用がありません")
            return self
        if self.kind == "RETIRED" and self.expense_amount:
            raise ValueError("除却の費用は、経費の仕訳で登録してください")
        received = self.proceeds_amount or self.insurance_amount
        if (received or self.expense_amount) and not self.cash_account_code:
            raise ValueError("代金を受け取った科目を選んでください")
        return self


class RuleSource(Output):
    title: str
    url: str


class CalculationStep(Output):
    """計算の 1 つの段階の、式、入力、結果、根拠の税マスタ。"""

    formula: str
    inputs: dict[str, int | str]
    result: int
    target: str
    sources: list[RuleSource]


class YearDepreciation(Output):
    year: int
    opening_book_amount: int
    months: int
    depreciation_amount: int
    business_num: int
    business_den: int
    expense_amount: int
    closing_book_amount: int
    steps: list[CalculationStep]
    entry: journal.EntryRef | None


class Disposal(Output):
    kind: DisposalKind
    disposed_on: date
    proceeds_amount: int
    insurance_amount: int
    expense_amount: int
    entries: list[journal.EntryRef]


class FixedAsset(AssetFields):
    id: str
    account_name: str
    private_use_reduction_amount: int
    acquisition_entry: journal.EntryRef | None
    # 計上済みの償却
    history: list[YearDepreciation]
    disposal: Disposal | None
    # 締めた年分で償却を計上していて、計算に使う値を変えられない
    is_fixed: bool
    voided_at: str | None


class Schedule(Output):
    """登録する前に示す、償却の予定。"""

    asset: FixedAsset
    years: list[YearDepreciation]


class AssetList(Output):
    items: list[FixedAsset]


class TreatmentOption(Output):
    treatment: TreatmentName
    name: str
    is_available: bool
    # 選べない理由か、選ぶときの注意
    note: str | None


class OptionList(Output):
    items: list[TreatmentOption]
    # 使い始めた年分の、特例の限度額と、使った額
    special_limit_amount: int
    special_used_amount: int


class DepreciationItem(Output):
    asset: FixedAsset
    result: YearDepreciation


class AccountCheck(Output):
    """台帳の期末の未償却残高と、科目の残高の比べ。"""

    account_code: str
    account_name: str
    register_amount: int
    ledger_amount: int


class DepreciationReport(Output):
    plan: adjustments.AdjustmentPlan
    items: list[DepreciationItem]
    accounts: list[AccountCheck]
    special_limit_amount: int
    special_used_amount: int


class UnregisteredEntry(Output):
    """固定資産の科目を増やしたのに、台帳に無い取得。"""

    entry: journal.JournalEntry
    account_code: str
    account_name: str
    amount: int


class UnregisteredList(Output):
    items: list[UnregisteredEntry]


# 参照


def list_assets(ctx: Context) -> AssetList:
    return AssetList(items=_load(ctx, schema.fixed_asset.c.voided_at.is_(None)))


def get_asset(ctx: Context, asset_id: str) -> FixedAsset:
    found = _load(ctx, schema.fixed_asset.c.id == asset_id)
    if not found:
        raise not_found("固定資産")
    return found[0]


def _load(ctx: Context, *where: ColumnElement[bool]) -> list[FixedAsset]:
    c = ctx.connection
    a, n = schema.fixed_asset, schema.account
    rows = c.execute(
        select(a, n.c.name.label("account_name"))
        .join(n, n.c.code == a.c.account_code)
        .where(*where)
        .order_by(a.c.service_started_on, a.c.id)
    ).all()
    ids = [r.id for r in rows]
    entry_ids = {r.acquisition_entry_id for r in rows if r.acquisition_entry_id}

    usages: dict[str, list[UsagePeriod]] = defaultdict(list)
    u = schema.fixed_asset_usage
    for r in c.execute(select(u).where(u.c.asset_id.in_(ids)).order_by(u.c.valid_from)):
        usages[r.asset_id].append(
            UsagePeriod(
                business_num=r.business_num,
                business_den=r.business_den,
                valid_from=r.valid_from,
                valid_to=r.valid_to,
            )
        )
    optional: dict[str, list[OptionalAmount]] = defaultdict(list)
    o = schema.fixed_asset_optional_amount
    for r in c.execute(select(o).where(o.c.asset_id.in_(ids)).order_by(o.c.year)):
        optional[r.asset_id].append(OptionalAmount(year=r.year, amount=r.amount))

    d, x = schema.fixed_asset_disposal, schema.fixed_asset_disposal_entry
    disposals = {
        r.asset_id: r
        for r in c.execute(select(d).where(d.c.asset_id.in_(ids), d.c.voided_at.is_(None)))
    }
    disposal_entries: dict[str, list[str]] = defaultdict(list)
    for r in c.execute(select(x).where(x.c.disposal_id.in_([r.id for r in disposals.values()]))):
        disposal_entries[r.disposal_id].append(r.journal_entry_id)
        entry_ids.add(r.journal_entry_id)

    p, y = schema.depreciation, schema.fiscal_year
    history: dict[str, list[Row[Any]]] = defaultdict(list)
    for r in c.execute(
        select(p, y.c.state)
        .join(y, y.c.year == p.c.year)
        .where(p.c.asset_id.in_(ids))
        .order_by(p.c.year)
    ):
        history[r.asset_id].append(r)
        if r.journal_entry_id:
            entry_ids.add(r.journal_entry_id)
    e = schema.journal_entry
    refs = {
        r.id: journal.EntryRef(id=r.id, entry_no=r.entry_no)
        for r in c.execute(select(e.c.id, e.c.entry_no).where(e.c.id.in_(list(entry_ids))))
    }

    names = set(AssetFields.model_fields) - {"usages", "optional_amounts"}
    result = []
    for r in rows:
        values = {n: r._mapping[n] for n in names}
        for flag in ("is_rental", "is_short_lived", "is_converted"):
            values[flag] = bool(values[flag])
        disposal = disposals.get(r.id)
        result.append(
            FixedAsset(
                **values,
                id=r.id,
                account_name=r.account_name,
                private_use_reduction_amount=r.private_use_reduction_amount,
                usages=usages[r.id],
                optional_amounts=optional[r.id],
                acquisition_entry=refs.get(r.acquisition_entry_id),
                history=[
                    YearDepreciation(
                        year=h.year,
                        opening_book_amount=h.opening_book_amount,
                        months=h.months,
                        depreciation_amount=h.depreciation_amount,
                        business_num=h.business_num,
                        business_den=h.business_den,
                        expense_amount=h.expense_amount,
                        closing_book_amount=h.closing_book_amount,
                        steps=[],
                        entry=refs.get(h.journal_entry_id),
                    )
                    for h in history[r.id]
                ],
                disposal=Disposal(
                    kind=disposal.kind,
                    disposed_on=disposal.disposed_on,
                    proceeds_amount=disposal.proceeds_amount,
                    insurance_amount=disposal.insurance_amount,
                    expense_amount=disposal.expense_amount,
                    entries=sorted(
                        (refs[i] for i in disposal_entries[disposal.id]),
                        key=lambda ref: ref.entry_no,
                    ),
                )
                if disposal
                else None,
                is_fixed=any(h.state == "CLOSED" for h in history[r.id]),
                voided_at=r.voided_at,
            )
        )
    return result


def unregistered(ctx: Context) -> UnregisteredList:
    """固定資産の科目の借方のうち、台帳に結び付いていないもの。"""
    x, a, f = schema.posted_line, schema.account, schema.fixed_asset
    r = schema.journal_entry.alias()
    registered = select(f.c.acquisition_entry_id).where(
        f.c.voided_at.is_(None), f.c.acquisition_entry_id.is_not(None)
    )
    rows = ctx.connection.execute(
        select(
            x.c.entry_id,
            x.c.account_code,
            a.c.name.label("account_name"),
            func.sum(x.c.amount).label("amount"),
        )
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            a.c.report_line.in_([n for n in ASSET_LINES if n != "ASSET_EXTRA"])
            | (a.c.code == "startup_costs"),
            x.c.side == "DEBIT",
            x.c.kind == "NORMAL",
            r.c.id.is_(None),
            x.c.entry_id.not_in(registered),
        )
        .group_by(x.c.entry_id, x.c.account_code)
        .order_by(func.min(x.c.entry_date), func.min(x.c.entry_no))
    ).all()
    entries = {e.id: e for e in journal.load_entries(ctx, [row.entry_id for row in rows])}
    return UnregisteredList(
        items=[
            UnregisteredEntry(
                entry=entries[row.entry_id],
                account_code=row.account_code,
                account_name=row.account_name,
                amount=row.amount,
            )
            for row in rows
        ]
    )


# 計算


def _model(ctx: Context, asset: FixedAsset) -> calc.Asset:
    disposal = calc.Disposal(asset.disposal.disposed_on) if asset.disposal else None
    if asset.asset_class == "DEFERRED":
        # 開業費は、廃業した日で終わる
        closed = next(
            (y.closed_business_on for y in list_years(ctx).items if y.closed_business_on), None
        )
        disposal = calc.Disposal(closed) if closed else None
    return calc.Asset(
        asset_class=calc.AssetClass(asset.asset_class),
        treatment=calc.Treatment(asset.treatment),
        acquired_on=asset.acquired_on,
        service_started_on=asset.service_started_on,
        cost=asset.acquisition_amount,
        usages=tuple(
            calc.Usage(Ratio(u.business_num, u.business_den), u.valid_from, u.valid_to)
            for u in asset.usages
        ),
        useful_life=asset.useful_life_years,
        disposal=disposal,
        private_use_reduction=asset.private_use_reduction_amount,
        opening_year=asset.opening_year,
        opening_book=asset.opening_book_amount,
        opening_revised_cost=asset.opening_revised_cost_amount,
        optional_amounts={o.year: o.amount for o in asset.optional_amounts},
    )


def _calculate(ctx: Context, asset: FixedAsset, year: int) -> calc.YearResult | None:
    """保存した前の年分の結果から、1 つの年分を計算する。"""
    p = schema.depreciation
    row = ctx.connection.execute(
        select(p)
        .where(p.c.asset_id == asset.id, p.c.year < year)
        .order_by(p.c.year.desc())
        .limit(1)
    ).one_or_none()
    previous = (
        calc.PreviousResult(row.year, row.closing_book_amount, row.revised_cost_amount)
        if row
        else None
    )
    return calc.calculate_year(_model(ctx, asset), year, previous, DatabaseRules(ctx.connection))


def _steps(steps: Sequence[Step]) -> list[CalculationStep]:
    return [
        CalculationStep(
            formula=s.formula,
            inputs=dict(s.inputs),
            result=s.result,
            target=s.target,
            sources=[RuleSource(title=r.source_title, url=r.source_url) for r in s.rules],
        )
        for s in steps
    ]


def _year_output(result: calc.YearResult, entry: journal.EntryRef | None) -> YearDepreciation:
    return YearDepreciation(
        year=result.year,
        opening_book_amount=result.opening_book,
        months=result.months,
        depreciation_amount=result.depreciation,
        business_num=result.business_ratio.num,
        business_den=result.business_ratio.den,
        expense_amount=result.expense,
        closing_book_amount=result.closing_book,
        steps=_steps(result.steps),
        entry=entry,
    )


def _planned(
    ctx: Context, asset: FixedAsset, result: calc.YearResult
) -> adjustments.PlannedEntry | None:
    if result.depreciation == 0:
        return None
    lines = []
    for role, amount in (
        ("DEPRECIATION", result.expense),
        ("OWNER_DRAW", result.private_amount),
    ):
        if amount:
            account = masters.role_account(ctx, role)  # type: ignore[arg-type]
            lines.append(
                adjustments.PlannedLine(
                    side="DEBIT",
                    account_code=account.code,
                    amount=amount,
                    tax_category_code=account.default_tax_category,
                    tax_date=_entry_date(asset, result.year)
                    if account.default_tax_category
                    else None,
                )
            )
    lines.append(
        adjustments.PlannedLine(
            side="CREDIT", account_code=asset.account_code, amount=result.depreciation
        )
    )
    return adjustments.PlannedEntry(
        key=asset.id,
        entry_date=_entry_date(asset, result.year),
        description=f"減価償却 {asset.name}",
        lines=lines,
    )


def _entry_date(asset: FixedAsset, year: int) -> date:
    end = date(year, 12, 31)
    return (
        min(end, asset.disposal.disposed_on)
        if (asset.disposal and asset.disposal.disposed_on.year == year)
        else end
    )


@dataclass(frozen=True)
class _Computed:
    asset: FixedAsset
    result: calc.YearResult


def _compute(
    ctx: Context, year: int
) -> tuple[list[_Computed], list[adjustments.CalculationProblem]]:
    computed = []
    problems = []
    for asset in list_assets(ctx).items:
        try:
            result = _calculate(ctx, asset, year)
        except (calc.DepreciationInputError, RuleMissingError) as error:
            problems.append(
                adjustments.CalculationProblem(
                    code=getattr(error, "code", "tax_rule_missing"),
                    message=f"{asset.name}：{error}",
                    target_id=asset.id,
                )
            )
            continue
        if result:
            computed.append(_Computed(asset, result))
    return computed, problems


def _plan(
    ctx: Context,
    year: int,
    computed: Sequence[_Computed],
    problems: Sequence[adjustments.CalculationProblem],
) -> adjustments.AdjustmentPlan:
    entries = [e for x in computed if (e := _planned(ctx, x.asset, x.result))]
    found = adjustments.plan(
        ctx,
        year,
        KIND,
        entries,
        problems,
        basis=[[x.asset.id, *_columns(x.result).values()] for x in computed],
    )
    if found.status in ("NONE", "CURRENT") and not _is_saved(ctx, year, computed):
        # 仕訳が無いか同じでも、保存した計算の結果が違えば、登録し直す
        status: adjustments.Status = "STALE" if _saved(ctx, year) else "MISSING"
        return found.model_copy(update={"status": status})
    if found.status == "NONE" and computed:
        # 償却の額が 0 円でも、計算した結果は登録してある
        return found.model_copy(update={"status": "CURRENT"})
    return found


def results(ctx: Context, year: int) -> list[tuple[FixedAsset, calc.YearResult]]:
    """計算できる資産の、その年分の結果。"""
    return [(x.asset, x.result) for x in _compute(ctx, year)[0]]


def ratio_at_disposal(ctx: Context, asset: FixedAsset) -> Ratio:
    assert asset.disposal is not None
    return ratio_on(_model(ctx, asset).usages, asset.disposal.disposed_on)


def plan(ctx: Context, year: int) -> adjustments.AdjustmentPlan:
    get_year(ctx, year)
    return _plan(ctx, year, *_compute(ctx, year))


def report(ctx: Context, year: int) -> DepreciationReport:
    fiscal_year = get_year(ctx, year)
    computed, problems = _compute(ctx, year)
    planned = _plan(ctx, year, computed, problems)
    return DepreciationReport(
        plan=planned,
        items=[
            DepreciationItem(
                asset=x.asset,
                result=_year_output(
                    x.result, next((h.entry for h in x.asset.history if h.year == year), None)
                ),
            )
            for x in computed
        ],
        accounts=account_checks(ctx, year),
        special_limit_amount=_special_limit(ctx, fiscal_year),
        special_used_amount=_special_used(ctx, year),
    )


def apply(ctx: Context, year: int, data: adjustments.ApplyInput) -> adjustments.AdjustmentPlan:
    computed, problems = _compute(ctx, year)
    planned = _plan(ctx, year, computed, problems)
    adjustments.check_hash(planned, data)
    _register(ctx, year, computed, planned)
    return plan(ctx, year)


def _register(
    ctx: Context, year: int, computed: Sequence[_Computed], planned: adjustments.AdjustmentPlan
) -> None:
    ids = adjustments.apply(ctx, planned, KIND)
    p = schema.depreciation
    ctx.connection.execute(p.delete().where(p.c.year == year))
    for x in computed:
        ctx.connection.execute(
            p.insert().values(
                asset_id=x.asset.id,
                year=year,
                journal_entry_id=ids.get(x.asset.id),
                **_columns(x.result),
            )
        )


def _columns(result: calc.YearResult) -> dict[str, Any]:
    return {
        "opening_book_amount": result.opening_book,
        "base_amount": result.base,
        "rate_num": result.rate.num if result.rate else None,
        "rate_den": result.rate.den if result.rate else None,
        "tax_rule_set_id": result.rate_rule_set_id,
        "revised_cost_amount": result.revised_cost,
        "guarantee_amount": result.guarantee,
        "months": result.months,
        "depreciation_amount": result.depreciation,
        "business_num": result.business_ratio.num,
        "business_den": result.business_ratio.den,
        "expense_amount": result.expense,
        "closing_book_amount": result.closing_book,
    }


def _saved(ctx: Context, year: int) -> dict[str, dict[str, Any]]:
    p = schema.depreciation
    return {
        r.asset_id: dict(r._mapping)
        for r in ctx.connection.execute(select(p).where(p.c.year == year))
    }


def _is_saved(ctx: Context, year: int, computed: Sequence[_Computed]) -> bool:
    saved = _saved(ctx, year)
    return {x.asset.id for x in computed} == set(saved) and all(
        all(saved[x.asset.id][k] == v for k, v in _columns(x.result).items()) for x in computed
    )


def account_checks(ctx: Context, year: int) -> list[AccountCheck]:
    """計上済みの償却を引いた、台帳の未償却残高と、科目の残高を、科目ごとに比べる。"""
    end = date(year, 12, 31)
    accounts = balances.load_accounts(ctx)
    register: dict[str, int] = defaultdict(int)
    for asset in list_assets(ctx).items:
        register[asset.account_code] += _book_on(asset, end)
    current = balances.at(ctx, end, balances.openings(ctx)[year])
    f = schema.fixed_asset
    used = set(ctx.connection.execute(select(f.c.account_code)).scalars())
    codes = [
        code
        for code, info in accounts.items()
        if code in used
        or (info.report_line in ASSET_LINES and info.report_line != "ASSET_EXTRA")
        or code == "startup_costs"
    ]
    return [
        AccountCheck(
            account_code=code,
            account_name=accounts[code].name,
            register_amount=register[code],
            ledger_amount=current.get(code, 0),
        )
        for code in codes
        if register[code] or current.get(code, 0)
    ]


def _book_on(asset: FixedAsset, day: date) -> int:
    """計上済みの償却を引いた、day の帳簿価額。"""
    started = date(asset.opening_year, 1, 1) if asset.opening_year else asset.acquired_on
    if asset.is_converted:
        started = asset.service_started_on
    if started > day:
        return 0
    disposal = asset.disposal
    if disposal and disposal.disposed_on <= day and asset.treatment != "LUMP_SUM_3Y":
        return 0
    done = [h for h in asset.history if h.year <= day.year]
    if done:
        return done[-1].closing_book_amount
    if asset.opening_book_amount is not None:
        return asset.opening_book_amount
    return asset.acquisition_amount - asset.private_use_reduction_amount


# 登録と変更


def options(
    ctx: Context,
    *,
    asset_class: AssetClassName,
    acquired_on: date,
    service_started_on: date,
    acquisition_amount: int,
    is_rental: bool = False,
    is_short_lived: bool = False,
    asset_id: str | None = None,
) -> OptionList:
    """選べる処理。選べないものには、理由を付ける。"""
    years = {y.year: y for y in list_years(ctx).items}
    fiscal_year = years.get(service_started_on.year)
    rules = DatabaseRules(ctx.connection)
    is_blue = fiscal_year is not None and fiscal_year.settings.return_type == "BLUE"
    try:
        available = calc.available_treatments(
            calc.AssetClass(asset_class),
            acquired_on,
            acquisition_amount,
            rules,
            is_blue=is_blue,
            is_rental=is_rental,
            is_short_lived=is_short_lived,
        )
    except RuleMissingError as error:
        raise _missing_rule(error) from error
    limit = _special_limit(ctx, fiscal_year) if fiscal_year else 0
    used = _special_used(ctx, service_started_on.year, asset_id)
    items = []
    for name in _candidates(asset_class):
        is_available = name in {t.value for t in available}
        note = None
        if not is_available:
            note = _reason(name, available, acquired_on, is_blue=is_blue, is_rental=is_rental)
        elif name == "SMALL_ASSET_SPECIAL":
            rest = max(0, limit - used)
            note = f"今年の残りの限度額 {rest:,} 円"
            is_available = acquisition_amount <= rest
        elif name == "DECLINING_BALANCE":
            note = "税務署に、償却方法の届出書を出しているときだけ選べます"
        items.append(
            TreatmentOption(
                treatment=name,
                name=TREATMENT_NAMES[name],
                is_available=is_available,
                note=note,
            )
        )
    items.sort(key=lambda x: not x.is_available)
    return OptionList(items=items, special_limit_amount=limit, special_used_amount=used)


def _candidates(asset_class: str) -> tuple[str, ...]:
    if asset_class == "DEFERRED":
        return ("DEFERRED_OPTIONAL", "DEFERRED_EQUAL")
    return (
        "EXPENSE",
        "STRAIGHT_LINE",
        "DECLINING_BALANCE",
        "LUMP_SUM_3Y",
        "SMALL_ASSET_SPECIAL",
    )


def _reason(
    name: str,
    available: Sequence[calc.Treatment],
    acquired_on: date,
    *,
    is_blue: bool,
    is_rental: bool,
) -> str:
    if not available:
        return f"{acquired_on} に取得した資産には対応していません"
    if available == [calc.Treatment.EXPENSE]:
        return "少額の資産は、使い始めた年の経費にします"
    if is_rental and name in ("EXPENSE", "LUMP_SUM_3Y", "SMALL_ASSET_SPECIAL"):
        return "貸付け用の資産には使えません"
    if name == "SMALL_ASSET_SPECIAL" and not is_blue:
        return "青色申告の年分だけに使えます"
    if name == "DECLINING_BALANCE":
        return "この種類の資産では選べません"
    return "取得価額か取得日が、条件に合いません"


def _missing_rule(error: Exception) -> Problem:
    return unprocessable("tax_rule_missing", f"税マスタの値がありません：{error}")


def _special_limit(ctx: Context, year: FiscalYear) -> int:
    return calc.special_limit(
        year.year,
        DatabaseRules(ctx.connection),
        opened_on=year.book_start_date if year.is_opening_year else None,
        closed_on=year.closed_business_on,
    )


def _special_used(ctx: Context, year: int, except_id: str | None = None) -> int:
    f = schema.fixed_asset
    total = ctx.connection.execute(
        select(func.coalesce(func.sum(f.c.acquisition_amount), 0)).where(
            f.c.voided_at.is_(None),
            f.c.treatment == "SMALL_ASSET_SPECIAL",
            func.substr(f.c.service_started_on, 1, 4) == str(year),
            f.c.id != (except_id or ""),
        )
    ).scalar_one()
    return int(total)


def create_asset(ctx: Context, data: AssetInput) -> FixedAsset:
    asset_id = new_id()
    _check_closed(ctx, data)
    reduction = _check(ctx, data, None)
    entry_id = data.acquisition_entry_id
    if data.is_converted:
        entry_id = _post_conversion(ctx, data, reduction)
    values = _values(data)
    ctx.connection.execute(
        schema.fixed_asset.insert().values(
            **{
                **values,
                "id": asset_id,
                "acquisition_entry_id": entry_id,
                "private_use_reduction_amount": reduction,
                "created_at": now_utc(),
                "actor": ctx.actor,
            }
        )
    )
    _write_periods(ctx, asset_id, data)
    made = get_asset(ctx, asset_id)
    _check_calculation(ctx, made)
    return made


def preview(ctx: Context, data: AssetInput) -> Schedule:
    """登録したときの、資産と償却の予定。"""
    made = create_asset(ctx, data)
    results = calc.schedule(
        _model(ctx, made),
        made.service_started_on.year + SCHEDULE_YEARS,
        DatabaseRules(ctx.connection),
    )
    # 償却を終えた後の、0 円の年は示さない
    while results and results[-1].depreciation == 0:
        results.pop()
    return Schedule(asset=made, years=[_year_output(r, None) for r in results])


def _values(data: AssetFields) -> dict[str, Any]:
    values = data.model_dump(mode="json", exclude={"usages", "optional_amounts"})
    for flag in ("is_rental", "is_short_lived", "is_converted"):
        values[flag] = int(values[flag])
    return values


def _write_periods(ctx: Context, asset_id: str, data: AssetFields) -> None:
    c = ctx.connection
    u, o = schema.fixed_asset_usage, schema.fixed_asset_optional_amount
    c.execute(u.delete().where(u.c.asset_id == asset_id))
    usages = data.usages or [
        UsagePeriod(business_num=100, business_den=100, valid_from=data.service_started_on)
    ]
    for usage in usages:
        c.execute(
            u.insert().values(id=new_id(), asset_id=asset_id, **usage.model_dump(mode="json"))
        )
    known = {r.year: r.amount for r in c.execute(select(o).where(o.c.asset_id == asset_id))}
    wanted = {x.year: x.amount for x in data.optional_amounts}
    for year in known.keys() | wanted.keys():
        if known.get(year) == wanted.get(year):
            continue
        if get_year(ctx, year).state == "CLOSED":
            raise year_closed(year)
        c.execute(o.delete().where(o.c.asset_id == asset_id, o.c.year == year))
        if year in wanted:
            c.execute(o.insert().values(asset_id=asset_id, year=year, amount=wanted[year]))


def _check_closed(ctx: Context, data: AssetFields) -> None:
    """締めた年分の償却費と帳簿価額が、後から変わらないこと。"""
    closed = [
        y.year
        for y in list_years(ctx).items
        if y.state == "CLOSED" and y.year >= data.service_started_on.year
    ]
    if closed:
        raise conflict(
            "year_closed",
            f"締めた {closed[0]} 年分の償却費が変わります。"
            "先に、新しい年分から順に締めを解除してください",
            years=closed,
        )


def _check(ctx: Context, data: AssetFields, asset_id: str | None) -> int:
    """登録できる内容であることを確かめ、転用までの減価の額を返す。"""

    def fail(field: str, message: str, code: str = "invalid_asset") -> Problem:
        return unprocessable(code, "固定資産の内容を確かめてください", [(f"/{field}", message)])

    account = masters.check_account_code(ctx, data.account_code, "/account_code")
    if (
        account.category != "ASSET"
        or account.report_line not in ASSET_LINES
        or account.system_role is not None
    ):
        raise fail("account_code", "固定資産か開業費の科目を選んでください")
    if data.acquired_on > data.service_started_on:
        raise fail("service_started_on", "取得日以後の日にしてください")
    first = first_book_day(ctx).year
    if data.service_started_on.year < first and data.opening_year != first:
        raise fail(
            "opening_year",
            f"帳簿の開始より前に使い始めた資産です。{first} 年の期首の未償却残高を入れてください",
        )
    if data.is_converted and data.opening_year is not None:
        raise fail("is_converted", "期首から引き継ぐ資産では、転用した後の残高を入れてください")
    last = max(y.year for y in list_years(ctx).items)
    if data.service_started_on.year > last:
        raise fail("service_started_on", "先に、その年の年分を作成してください")
    if data.opening_year is None:
        _check_treatment(ctx, data, asset_id, fail)
    if data.acquisition_entry_id and not data.is_converted:
        _check_entry(ctx, data, asset_id, fail)
    for a, b in zip(
        sorted(data.usages, key=lambda u: u.valid_from),
        sorted(data.usages, key=lambda u: u.valid_from)[1:],
        strict=False,
    ):
        if b.valid_from <= a.valid_to:
            raise fail("usages", "事業で使う割合の適用期間が重なっています")
    if not data.is_converted:
        return 0
    if data.useful_life_years is None:
        raise fail("useful_life_years", "耐用年数を入力してください")
    try:
        return calc.private_use_reduction(
            calc.AssetClass(data.asset_class),
            data.acquisition_amount,
            data.useful_life_years,
            data.acquired_on,
            data.service_started_on,
            DatabaseRules(ctx.connection),
        ).result
    except calc.DepreciationInputError as error:
        raise fail(error.code, str(error)) from error
    except RuleMissingError as error:
        raise _missing_rule(error) from error


def _check_treatment(ctx: Context, data: AssetFields, asset_id: str | None, fail: Any) -> None:
    found = options(
        ctx,
        asset_class=data.asset_class,
        acquired_on=data.acquired_on,
        service_started_on=data.service_started_on,
        acquisition_amount=data.acquisition_amount,
        is_rental=data.is_rental,
        is_short_lived=data.is_short_lived,
        asset_id=asset_id,
    )
    option = next((x for x in found.items if x.treatment == data.treatment), None)
    if option is None:
        raise fail("treatment", "資産の種類に使えない処理です")
    if not option.is_available:
        is_over = data.treatment == "SMALL_ASSET_SPECIAL" and (option.note or "").startswith("今年")
        raise fail(
            "treatment",
            f"特例の年間の限度額を超えます。{option.note}" if is_over else option.note,
            "special_limit_exceeded" if is_over else "treatment_not_available",
        )


def _check_entry(ctx: Context, data: AssetFields, asset_id: str | None, fail: Any) -> None:
    """取得の仕訳の額が、台帳の額より少なくないこと。"""
    entry = journal.get_entry(ctx, str(data.acquisition_entry_id))
    debit = sum(
        x.amount for x in entry.lines if x.side == "DEBIT" and x.account_code == data.account_code
    )
    f = schema.fixed_asset
    others = ctx.connection.execute(
        select(func.coalesce(func.sum(f.c.acquisition_amount), 0)).where(
            f.c.acquisition_entry_id == data.acquisition_entry_id,
            f.c.account_code == data.account_code,
            f.c.voided_at.is_(None),
            f.c.id != (asset_id or ""),
        )
    ).scalar_one()
    if entry.reversed_by or entry.kind == "REVERSAL" or debit < others + data.acquisition_amount:
        raise fail(
            "acquisition_entry_id",
            f"取得の仕訳の {data.account_code} の額は、残り {max(0, debit - others):,} 円です",
        )


def _post_conversion(ctx: Context, data: AssetFields, reduction: int) -> str:
    """家事用の資産を、転用日の未償却残高で事業に入れる仕訳。"""
    contribution = masters.role_account(ctx, "OWNER_CONTRIBUTION").code
    amount = data.acquisition_amount - reduction
    return journal.post(
        ctx,
        journal.EntryContent(
            entry_date=data.service_started_on,
            description=f"家事用からの転用 {data.name}"[:200],
            lines=[
                # 家事用の資産を移すだけで、仕入ではない
                journal.LineInput(
                    side="DEBIT",
                    account_code=data.account_code,
                    amount=amount,
                    tax_category_code="purchase_out_of_scope",
                ),
                journal.LineInput(side="CREDIT", account_code=contribution, amount=amount),
            ],
        ),
        kind="NORMAL",
    )


def _check_calculation(ctx: Context, asset: FixedAsset) -> None:
    """使い始めた年分から計算できること。"""
    model = _model(ctx, asset)
    try:
        calc.schedule(
            model, max(y.year for y in list_years(ctx).items), DatabaseRules(ctx.connection)
        )
    except calc.DepreciationInputError as error:
        raise unprocessable(
            "invalid_asset",
            "固定資産の内容を確かめてください",
            [(f"/{error.code}", str(error))],
        ) from error
    except RuleMissingError as error:
        raise _missing_rule(error) from error


def update_asset(ctx: Context, asset_id: str, data: AssetInput) -> FixedAsset:
    """すべての項目を送る。締めた年分で償却を計上した資産では、計算に使う値を変えられない。"""
    before = _editable(ctx, asset_id)
    if before.is_converted != data.is_converted:
        raise conflict(
            "asset_in_use", "転用かどうかは変えられません。取り消してから、登録し直してください"
        )
    if before.is_converted:
        data = data.model_copy(update={"acquisition_entry_id": before.acquisition_entry_id})
    basis = (
        "account_code",
        "asset_class",
        "acquired_on",
        "service_started_on",
        "acquisition_amount",
        "treatment",
        "useful_life_years",
        "opening_year",
        "opening_book_amount",
        "opening_revised_cost_amount",
    )
    changed = [n for n in basis if getattr(before, n) != getattr(data, n)]
    if changed and (before.is_fixed or before.disposal):
        raise conflict(
            "asset_in_use",
            "締めた年分で償却したか、除却や売却をした資産では、計算に使う値を変えられません",
            fields=changed,
        )
    if before.is_fixed:
        _check_past_usages(ctx, before, data)
    reduction = before.private_use_reduction_amount
    if changed:
        _check_closed(ctx, data)
        reduction = _check(ctx, data, asset_id)
    values = {**_values(data), "private_use_reduction_amount": reduction}
    if before.is_converted and changed:
        assert before.acquisition_entry is not None
        journal.reverse(ctx, before.acquisition_entry.id, "固定資産の変更")
        values["acquisition_entry_id"] = _post_conversion(ctx, data, reduction)
    f = schema.fixed_asset
    ctx.connection.execute(f.update().where(f.c.id == asset_id).values(**values))
    _write_periods(ctx, asset_id, data)
    ctx.audit(
        "fixed_asset",
        asset_id,
        "UPDATE",
        before.model_dump(mode="json", include=set(AssetFields.model_fields)),
        data.model_dump(mode="json"),
    )
    after = get_asset(ctx, asset_id)
    _check_calculation(ctx, after)
    return after


def _check_past_usages(ctx: Context, before: FixedAsset, data: AssetFields) -> None:
    """締めた年分の、事業で使う割合を変えていないこと。"""
    closed = [y.year for y in list_years(ctx).items if y.state == "CLOSED"]
    days = {
        day
        for u in (*before.usages, *data.usages)
        for day in (u.valid_from, u.valid_to)
        if day.year <= max(closed)
    } | {before.service_started_on, date(max(closed), 12, 31)}

    def ratio(usages: Sequence[UsagePeriod], day: date) -> tuple[int, int] | None:
        return next(
            ((u.business_num, u.business_den) for u in usages if u.valid_from <= day <= u.valid_to),
            None,
        )

    if any(ratio(before.usages, day) != ratio(data.usages, day) for day in days):
        raise conflict(
            "asset_in_use",
            "締めた年分の、事業で使う割合は変えられません。新しい割合を、適用期間を分けて足してください",
        )


def void_asset(ctx: Context, asset_id: str, data: VoidInput) -> FixedAsset:
    """誤って登録した資産を、台帳から除く。"""
    before = _editable(ctx, asset_id)
    if before.is_fixed or before.disposal:
        raise conflict(
            "asset_in_use", "締めた年分で償却したか、除却や売却をした資産は、取り消せません"
        )
    p = schema.depreciation
    for h in before.history:
        if h.entry:
            journal.reverse(ctx, h.entry.id, data.reason)
    ctx.connection.execute(p.delete().where(p.c.asset_id == asset_id))
    if before.is_converted and before.acquisition_entry:
        journal.reverse(ctx, before.acquisition_entry.id, data.reason)
    f = schema.fixed_asset
    values = {"voided_at": now_utc(), "void_reason": data.reason}
    ctx.connection.execute(f.update().where(f.c.id == asset_id).values(**values))
    ctx.audit("fixed_asset", asset_id, "VOID", None, values)
    return get_asset(ctx, asset_id)


def _editable(ctx: Context, asset_id: str) -> FixedAsset:
    found = get_asset(ctx, asset_id)
    if found.voided_at:
        raise conflict("asset_voided", "取り消した固定資産です")
    return found


# 除却、売却、転用


def dispose(ctx: Context, asset_id: str, data: DisposalInput) -> FixedAsset:
    """その年の償却を計上してから、残った帳簿価額を除く。"""
    before = _editable(ctx, asset_id)
    if before.disposal:
        raise conflict("already_disposed", "除却か売却を登録済みです")
    if before.asset_class == "DEFERRED":
        raise conflict("not_disposable", "開業費は、年分の設定で廃業日を入れると、残りを償却します")
    if data.disposed_on < before.service_started_on:
        raise unprocessable(
            "invalid_disposal",
            "使い始めた日より前の日です",
            [("/disposed_on", f"{before.service_started_on} 以後の日にしてください")],
        )
    year = get_year(ctx, data.disposed_on.year)
    if year.state == "CLOSED":
        raise year_closed(year.year)
    if any(h.year > year.year for h in before.history):
        raise conflict("later_year_depreciated", "後の年分で、償却を計上しています")
    _check_disposal(ctx, before, data, year)
    disposal_id = new_id()
    ctx.connection.execute(
        schema.fixed_asset_disposal.insert().values(
            id=disposal_id,
            asset_id=asset_id,
            kind=data.kind,
            disposed_on=data.disposed_on.isoformat(),
            proceeds_amount=data.proceeds_amount,
            insurance_amount=data.insurance_amount,
            expense_amount=data.expense_amount,
            created_at=now_utc(),
            actor=ctx.actor,
        )
    )
    asset = get_asset(ctx, asset_id)
    book = _depreciate_now(ctx, asset, year.year)
    ratio = ratio_on(_model(ctx, asset).usages, data.disposed_on)
    for title, lines in _disposal_entries(ctx, asset, data, book, ratio):
        entry_id = journal.post(
            ctx,
            journal.EntryContent(
                entry_date=data.disposed_on, description=f"{title} {asset.name}"[:200], lines=lines
            ),
            kind="NORMAL",
        )
        ctx.connection.execute(
            schema.fixed_asset_disposal_entry.insert().values(
                journal_entry_id=entry_id, disposal_id=disposal_id
            )
        )
    return get_asset(ctx, asset_id)


def _check_disposal(ctx: Context, asset: FixedAsset, data: DisposalInput, year: FiscalYear) -> None:
    def fail(field: str, message: str) -> Problem:
        return unprocessable(
            "invalid_disposal", "除却や売却の内容を確かめてください", [(f"/{field}", message)]
        )

    if data.cash_account_code:
        account = masters.check_account_code(ctx, data.cash_account_code, "/cash_account_code")
        if (
            account.category not in ("ASSET", "LIABILITY", "EQUITY")
            or account.system_role == "RECEIVABLE"
            or account.code == asset.account_code
        ):
            raise fail("cash_account_code", "預金や現金などの科目を選んでください")
    t = schema.tax_category
    side = ctx.connection.execute(
        select(t.c.side).where(t.c.code == data.tax_category_code)
    ).scalar()
    if side != "SALE":
        raise fail("tax_category_code", "売上の税区分を選んでください")
    starts = year.settings.taxable_from
    if (
        data.kind == "PRIVATE_USE"
        and data.proceeds_amount == 0
        and year.settings.consumption_tax_method != "EXEMPT"
        and starts
        and data.disposed_on >= starts
    ):
        # 消費税では、その時の時価で譲渡したものとみなす
        raise fail("proceeds_amount", "課税事業者の年分では、転用した時の時価を入力してください")


def _depreciate_now(ctx: Context, asset: FixedAsset, year: int) -> int:
    """この資産だけの、その年分の償却を計上し、残った帳簿価額を返す。"""
    try:
        result = _calculate(ctx, asset, year)
    except calc.DepreciationInputError as error:
        raise unprocessable(
            "invalid_disposal", str(error), [("/disposed_on", "計算できません")]
        ) from error
    p = schema.depreciation
    saved = next((h for h in asset.history if h.year == year), None)
    if saved and saved.entry:
        journal.reverse(ctx, saved.entry.id, "除却や売却による作り直し")
    ctx.connection.execute(p.delete().where(p.c.asset_id == asset.id, p.c.year == year))
    if result is None:
        return 0
    planned = _planned(ctx, asset, result)
    entry_id = None
    if planned:
        entry_id = journal.post(
            ctx,
            journal.EntryContent(
                entry_date=planned.entry_date,
                description=planned.description,
                lines=[journal.LineInput(**x.model_dump()) for x in planned.lines],
            ),
            kind="ADJUSTMENT",
            adjustment_type=KIND,
        )
    ctx.connection.execute(
        p.insert().values(
            asset_id=asset.id, year=year, journal_entry_id=entry_id, **_columns(result)
        )
    )
    return result.closing_book


def _disposal_entries(
    ctx: Context, asset: FixedAsset, data: DisposalInput, book: int, ratio: Ratio
) -> list[tuple[str, list[journal.LineInput]]]:
    """帳簿価額を除く仕訳、代金の仕訳、譲渡費用の仕訳。0 円のものは作らない。"""
    draw = masters.role_account(ctx, "OWNER_DRAW").code
    contribution = masters.role_account(ctx, "OWNER_CONTRIBUTION").code

    def line(side: journal.Side, code: str, amount: int, tax: str | None = None) -> Any:
        return (
            journal.LineInput(side=side, account_code=code, amount=amount, tax_category_code=tax)
            if amount
            else None
        )

    def split(amount: int) -> tuple[int, int]:
        business = multiply(amount, ratio, Rounding.FLOOR)
        return business, amount - business

    drafts: list[tuple[str, list[Any]]] = []
    # 一括償却資産は、手放しても帳簿に残し、3 年目まで償却する
    removed = 0 if asset.treatment == "LUMP_SUM_3Y" else book
    cash = data.cash_account_code or ""
    if data.kind == "RETIRED":
        recovered = data.proceeds_amount + data.insurance_amount
        if recovered > removed:
            raise unprocessable(
                "invalid_disposal",
                "廃材の価額と保険金が、帳簿価額より多くなっています",
                [
                    (
                        "/proceeds_amount",
                        f"帳簿価額の {removed:,} 円までにし、残りは雑収入などの仕訳で登録してください",
                    )
                ],
            )
        scrap, _ = split(data.proceeds_amount)
        # 税抜経理では、廃材の代金に含まれる消費税は、資産の回収にならない
        scrap_tax = journal.output_tax(ctx, scrap, data.tax_category_code, data.disposed_on)
        loss = calc.retirement_loss(removed, recovered - scrap_tax, ratio)
        drafts.append(
            (
                "除却",
                [
                    line("DEBIT", cash, recovered),
                    line("DEBIT", "asset_retirement_loss", loss.expense),
                    line("DEBIT", draw, loss.private_amount),
                    # 廃材を売った額は、消費税の売上として集計する
                    line("CREDIT", asset.account_code, scrap, data.tax_category_code),
                    line("CREDIT", asset.account_code, removed - (scrap - scrap_tax)),
                ],
            )
        )
    else:
        drafts.append(
            (
                "売却した資産の帳簿価額" if data.kind == "SOLD" else "家事への転用",
                [line("DEBIT", draw, removed), line("CREDIT", asset.account_code, removed)],
            )
        )
    if data.kind == "PRIVATE_USE":
        # 消費税では、時価で譲渡したものとみなす。所得には影響しない
        business, private = split(data.proceeds_amount)
        drafts.append(
            (
                "家事への転用の時価",
                [
                    line("DEBIT", draw, business),
                    line("CREDIT", contribution, business, data.tax_category_code),
                ],
            )
        )
    if data.kind == "SOLD":
        is_business = asset.treatment in BUSINESS_INCOME_TREATMENTS
        business, private = split(data.proceeds_amount)
        # 売却の額を消費税の売上として集計できるように、差額だけの行にしない
        income = "other_income" if is_business else contribution
        drafts.append(
            (
                "売却",
                [
                    line("DEBIT", cash, data.proceeds_amount),
                    line("CREDIT", income, business, data.tax_category_code),
                    line("CREDIT", contribution, private),
                ],
            )
        )
        business, private = split(data.expense_amount)
        drafts.append(
            (
                "売却の費用",
                [
                    line(
                        "DEBIT",
                        "fees" if is_business else draw,
                        business,
                        "purchase_taxable_standard",
                    ),
                    line("DEBIT", draw, private),
                    line("CREDIT", cash, data.expense_amount),
                ],
            )
        )
    return [(title, [x for x in lines if x]) for title, lines in drafts if any(lines)]


def void_disposal(ctx: Context, asset_id: str, data: VoidInput) -> FixedAsset:
    """除却や売却と、その年の償却を打ち消し、資産を使用中に戻す。"""
    asset = _editable(ctx, asset_id)
    if not asset.disposal:
        raise conflict("not_disposed", "除却も売却も登録していません")
    year = asset.disposal.disposed_on.year
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    if any(h.year > year for h in asset.history):
        raise conflict(
            "later_year_depreciated",
            "後の年分で償却を計上しています。後の年分の償却から直してください",
        )
    for ref in asset.disposal.entries:
        journal.reverse(ctx, ref.id, data.reason)
    p = schema.depreciation
    for h in asset.history:
        if h.year == year:
            if h.entry:
                journal.reverse(ctx, h.entry.id, data.reason)
            ctx.connection.execute(p.delete().where(p.c.asset_id == asset_id, p.c.year == year))
    d = schema.fixed_asset_disposal
    ctx.connection.execute(
        d.update()
        .where(d.c.asset_id == asset_id, d.c.voided_at.is_(None))
        .values(voided_at=now_utc(), void_reason=data.reason)
    )
    return get_asset(ctx, asset_id)
