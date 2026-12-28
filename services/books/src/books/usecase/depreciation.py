"""償却の計算と、決算の仕訳の計上。"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from arithmetic import Ratio, Step
from service_platform.tax_rules import RuleUse
from taxrules import RuleMissingError

from books.domain import depreciation as calc
from books.domain.depreciation.periods import ratio_on
from books.store import assets as store
from books.store.tax import DatabaseRules
from books.types.adjustments import (
    AdjustmentPlan,
    ApplyInput,
    CalculationProblem,
    PlannedEntry,
    PlannedLine,
    Status,
)
from books.types.assets import (
    AccountCheck,
    CalculationStep,
    DepreciationItem,
    DepreciationReport,
    FixedAsset,
    YearDepreciation,
)
from books.types.journal import EntryRef
from books.usecase import accounts, adjustments, balances
from books.usecase.asset_treatments import special_limit
from books.usecase.context import Context
from books.usecase.years import get_year, list_years

KIND: Literal["DEPRECIATION"] = "DEPRECIATION"
# 償却する資産を計上する、決算書の行
ASSET_LINES = (
    "BUILDINGS",
    "BUILDING_EQUIPMENT",
    "MACHINERY",
    "VEHICLES",
    "TOOLS",
    "ASSET_EXTRA",
)


def to_model(ctx: Context, asset: FixedAsset) -> calc.Asset:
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


def calculate_year(ctx: Context, asset: FixedAsset, year: int) -> calc.YearResult | None:
    """保存した前の年分の結果から、1 つの年分を計算する。"""
    previous = store.previous_result(ctx.connection, asset.id, year)
    return calc.calculate_year(to_model(ctx, asset), year, previous, DatabaseRules(ctx.connection))


def _steps(steps: Sequence[Step]) -> list[CalculationStep]:
    return [
        CalculationStep(
            formula=s.formula,
            inputs=dict(s.inputs),
            result=s.result,
            target=s.target,
            rules=[RuleUse.of(r) for r in s.rules],
        )
        for s in steps
    ]


def year_output(result: calc.YearResult, entry: EntryRef | None) -> YearDepreciation:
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


def planned_entry(ctx: Context, asset: FixedAsset, result: calc.YearResult) -> PlannedEntry | None:
    if result.depreciation == 0:
        return None
    lines = []
    for role, amount in (
        ("DEPRECIATION", result.expense),
        ("OWNER_DRAW", result.private_amount),
    ):
        if amount:
            account = accounts.role_account(ctx, role)  # type: ignore[arg-type]
            lines.append(
                PlannedLine(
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
        PlannedLine(side="CREDIT", account_code=asset.account_code, amount=result.depreciation)
    )
    return PlannedEntry(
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


def _compute(ctx: Context, year: int) -> tuple[list[_Computed], list[CalculationProblem]]:
    computed = []
    problems = []
    for asset in store.registered(ctx.connection):
        try:
            result = calculate_year(ctx, asset, year)
        except (calc.DepreciationInputError, RuleMissingError) as error:
            problems.append(
                CalculationProblem(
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
    problems: Sequence[CalculationProblem],
) -> AdjustmentPlan:
    entries = [e for x in computed if (e := planned_entry(ctx, x.asset, x.result))]
    found = adjustments.plan(
        ctx,
        year,
        KIND,
        entries,
        problems,
        basis=[[x.asset.id, *store.result_columns(x.result).values()] for x in computed],
    )
    if found.status in ("NONE", "CURRENT") and not _is_saved(ctx, year, computed):
        # 仕訳が無いか同じでも、保存した計算の結果が違えば、登録し直す
        status: Status = "STALE" if store.saved_results(ctx.connection, year) else "MISSING"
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
    return ratio_on(to_model(ctx, asset).usages, asset.disposal.disposed_on)


def plan(ctx: Context, year: int) -> AdjustmentPlan:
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
                result=year_output(
                    x.result, next((h.entry for h in x.asset.history if h.year == year), None)
                ),
            )
            for x in computed
        ],
        accounts=account_checks(ctx, year),
        special_limit_amount=special_limit(ctx, fiscal_year),
        special_used_amount=store.special_cost(ctx.connection, year),
    )


def apply(ctx: Context, year: int, data: ApplyInput) -> AdjustmentPlan:
    computed, problems = _compute(ctx, year)
    planned = _plan(ctx, year, computed, problems)
    adjustments.check_hash(planned, data)
    _register(ctx, year, computed, planned)
    return plan(ctx, year)


def _register(
    ctx: Context, year: int, computed: Sequence[_Computed], planned: AdjustmentPlan
) -> None:
    ids = adjustments.apply(ctx, planned, KIND)
    store.delete_results_of_year(ctx.connection, year)
    for x in computed:
        store.insert_result(ctx.connection, x.asset.id, ids.get(x.asset.id), x.result)


def _is_saved(ctx: Context, year: int, computed: Sequence[_Computed]) -> bool:
    saved = store.saved_results(ctx.connection, year)
    return {x.asset.id for x in computed} == set(saved) and all(
        all(saved[x.asset.id][k] == v for k, v in store.result_columns(x.result).items())
        for x in computed
    )


def account_checks(ctx: Context, year: int) -> list[AccountCheck]:
    """計上済みの償却を引いた、台帳の未償却残高と、科目の残高を、科目ごとに比べる。"""
    end = date(year, 12, 31)
    accounts = balances.load_accounts(ctx)
    register: dict[str, int] = defaultdict(int)
    for asset in store.registered(ctx.connection):
        register[asset.account_code] += _book_on(asset, end)
    current = balances.at(ctx, end, balances.openings(ctx)[year])
    used = store.used_accounts(ctx.connection)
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
