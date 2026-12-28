"""資産ごとの、選べる償却の処理。"""

from collections.abc import Sequence
from datetime import date

from service_platform.problems import Problem, unprocessable
from taxrules import RuleMissingError

from books.domain import depreciation as calc
from books.store import assets as store
from books.store.tax import DatabaseRules
from books.types.assets import (
    AssetClassName,
    OptionList,
    TreatmentOption,
)
from books.types.years import FiscalYear
from books.usecase.context import Context
from books.usecase.years import list_years

TREATMENT_NAMES: dict[str, str] = {
    "EXPENSE": "使い始めた年の経費",
    "LUMP_SUM_3Y": "一括償却資産",
    "SMALL_ASSET_SPECIAL": "少額減価償却資産の特例",
    "STRAIGHT_LINE": "定額法",
    "DECLINING_BALANCE": "定率法",
    "DEFERRED_EQUAL": "60 か月の均等償却",
    "DEFERRED_OPTIONAL": "任意償却",
}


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
        raise missing_rule(error) from error
    limit = special_limit(ctx, fiscal_year) if fiscal_year else 0
    used = store.special_cost(ctx.connection, service_started_on.year, asset_id)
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


def missing_rule(error: Exception) -> Problem:
    return unprocessable("tax_rule_missing", f"税マスタの値がありません：{error}")


def special_limit(ctx: Context, year: FiscalYear) -> int:
    return calc.special_limit(
        year.year,
        DatabaseRules(ctx.connection),
        opened_on=year.book_start_date if year.is_opening_year else None,
        closed_on=year.closed_business_on,
    )
