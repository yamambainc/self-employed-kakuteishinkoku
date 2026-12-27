"""申告の年分、設定、所得の種類。"""

import json
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found
from sqlalchemy import func, select

from filing.store import schema
from filing.usecase.context import Context

ElectronicBooks = Literal["NONE", "SUPERIOR", "SEAMLESS"]
IncomeKind = Literal[
    "REAL_ESTATE",
    "INTEREST",
    "DIVIDEND",
    "SALARY",
    "PUBLIC_PENSION",
    "MISC_BUSINESS",
    "MISC_OTHER",
    "TRANSFER",
    "OCCASIONAL",
    "GENERAL_STOCK",
    "LISTED_STOCK",
    "LISTED_DIVIDEND",
    "FUTURES",
]
# 新しい年分に写す申告情報。金額は写さない
_COPIED = {
    "TAXPAYER": (),
    "BUSINESS": ("special_circumstances",),
    "FAMILY": (
        "income_amount",
        "worked_months",
        "salary_amount",
        "bonus_amount",
        "withheld_amount",
    ),
}


class YearSettings(Input):
    electronic_books: ElectronicBooks = "NONE"
    # その年にある、事業以外の所得
    income_kinds: list[IncomeKind] = Field(default=[], max_length=20)


class YearInput(Input):
    year: int = Field(ge=2025, le=2100)


class FilingYear(Output):
    year: int
    state: Literal["OPEN", "FINALIZED"]
    active_import_id: str | None
    settings: YearSettings


class FilingYearList(Output):
    items: list[FilingYear]


def list_years(ctx: Context) -> FilingYearList:
    y, s, k = schema.filing_year, schema.filing_year_setting, schema.filing_year_income_kind
    kinds: dict[int, list[IncomeKind]] = {}
    for row in ctx.connection.execute(select(k)):
        kinds.setdefault(row.year, []).append(row.kind)
    return FilingYearList(
        items=[
            FilingYear(
                year=row.year,
                state=row.state,
                active_import_id=row.active_import_id,
                settings=YearSettings(
                    electronic_books=row.electronic_books,
                    income_kinds=sorted(kinds.get(row.year, []), key=schema.INCOME_KINDS.index),
                ),
            )
            for row in ctx.connection.execute(
                select(y, s.c.electronic_books).join(s, s.c.year == y.c.year).order_by(y.c.year)
            )
        ]
    )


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
    c, y = ctx.connection, schema.filing_year
    if c.execute(select(y.c.year).where(y.c.year == data.year)).first():
        raise conflict("year_exists", "この年分は作成済みです")
    last = c.execute(select(func.max(y.c.year)).where(y.c.year < data.year)).scalar()
    settings = get_year(ctx, last).settings if last else YearSettings()
    c.execute(y.insert().values(year=data.year, state="OPEN"))
    c.execute(
        schema.filing_year_setting.insert().values(
            year=data.year, electronic_books=settings.electronic_books
        )
    )
    write_kinds(ctx, data.year, settings.income_kinds)
    if last:
        _copy_inputs(ctx, last, data.year)
    return get_year(ctx, data.year)


def _copy_inputs(ctx: Context, last: int, year: int) -> None:
    i = schema.filing_input
    for row in ctx.connection.execute(
        select(i).where(i.c.year == last, i.c.type.in_(list(_COPIED))).order_by(i.c.id)
    ).all():
        content = json.loads(row.content_json)
        for name in _COPIED[row.type]:
            content.pop(name, None)
        ctx.connection.execute(
            i.insert().values(
                id=new_id(),
                year=year,
                type=row.type,
                content_json=json.dumps(content, ensure_ascii=False),
                created_at=now_utc(),
                actor=ctx.actor,
            )
        )


def write_kinds(ctx: Context, year: int, kinds: list[IncomeKind]) -> None:
    k = schema.filing_year_income_kind
    ctx.connection.execute(k.delete().where(k.c.year == year))
    for kind in dict.fromkeys(kinds):
        ctx.connection.execute(k.insert().values(year=year, kind=kind))
