"""課税事業者だった期間。"""

from collections.abc import Sequence
from datetime import date, timedelta

from sqlalchemy import select

from books.domain.consumption_tax import Period
from books.store import schema
from books.usecase.context import Context
from books.usecase.years import list_years


def taxable_periods(ctx: Context) -> list[Period]:
    """帳簿の年分の設定から求める。帳簿より前は、最初の年分の確認の答えで決める。"""
    years = list_years(ctx).items
    found = [
        Period(y.settings.taxable_from, date(y.year, 12, 31))
        for y in years
        if y.settings.consumption_tax_method != "EXEMPT" and y.settings.taxable_from
    ]
    t = schema.fiscal_year_confirmation
    answer = ctx.connection.execute(
        select(t.c.answer).where(t.c.code == "PRIOR_TAXABLE_PERIOD", t.c.invalidated_at.is_(None))
    ).scalar()
    if years and answer == "YES":
        found.insert(0, Period(date.min, years[0].book_start_date - timedelta(days=1)))
    return found


def covers(periods: Sequence[Period], day: date) -> bool:
    return any(p.covers(day) for p in periods)
