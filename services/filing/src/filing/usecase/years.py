"""申告の年分、設定、所得の種類。"""

import json
from typing import Any

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found

from filing.store import inputs
from filing.store import years as store
from filing.types.years import FilingYear, FilingYearList, YearInput, YearSettings
from filing.usecase.context import Context


def list_years(ctx: Context) -> FilingYearList:
    return FilingYearList(items=store.registered(ctx.connection))


def get_year(ctx: Context, year: int) -> FilingYear:
    for item in list_years(ctx).items:
        if item.year == year:
            return item
    raise not_found("申告の年分")


def open_year(ctx: Context, year: int) -> FilingYear:
    """変更できる年分。確定していればエラーにする。"""
    found = get_year(ctx, year)
    if found.state == "FINALIZED":
        raise finalized(year)
    return found


def finalized(year: int) -> Problem:
    return conflict("filing_finalized", f"{year} 年分の申告は確定しています")


def create_year(ctx: Context, data: YearInput) -> FilingYear:
    """直前の年分の設定と、変わりにくい申告情報を写す。"""
    years = list_years(ctx).items
    if any(x.year == data.year for x in years):
        raise conflict("year_exists", "この年分は作成済みです")
    later = [x.year for x in years if x.year > data.year and x.state == "FINALIZED"]
    if later:
        # 前の年分の損失が変わると、確定した計算と合わなくなる
        raise conflict(
            "later_year_finalized",
            "後の年分の申告が確定しています。先に、新しい年分から順に確定を解除してください",
            years=later,
        )
    # 直前の年分
    last = max((x for x in years if x.year < data.year), key=lambda x: x.year, default=None)
    store.insert(ctx.connection, data.year, last.settings if last else YearSettings())
    if last:
        _copy_inputs(ctx, last.year, data.year)
    return get_year(ctx, data.year)


def _copied(kind: str, content: dict[str, Any]) -> dict[str, Any] | None:
    """新しい年分に写す、変わりにくい情報。金額は写さない。"""
    match kind:
        case "TAXPAYER":
            return content
        case "BUSINESS":
            left = {"special_circumstances", "revenue_two_years_ago_amount"}
            return {k: v for k, v in content.items() if k not in left}
        case "FAMILY":
            kept = {"type", "name", "name_kana", "relation", "relation_name", "birth_date"}
            return {k: v for k, v in content.items() if k in kept}
        case _:
            return None


def _copy_inputs(ctx: Context, last: int, year: int) -> None:
    for x in inputs.registered(ctx.connection, last):
        content = _copied(x.type, json.loads(x.content_json))
        if content is None:
            continue
        inputs.insert(
            ctx.connection,
            new_id(),
            year,
            {"type": x.type, "content_json": json.dumps(content, ensure_ascii=False)},
            created_at=now_utc(),
            actor=ctx.actor,
        )
