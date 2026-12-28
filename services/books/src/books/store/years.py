"""年分と設定。"""

from datetime import date
from typing import Any

from sqlalchemy import Connection, Row, func, select

from books.store import schema
from books.types.years import FiscalYear, Settings

_FLAGS = ("has_taxable_election", "is_exemption_restricted")


def registered(connection: Connection) -> list[FiscalYear]:
    """古い順。"""
    y, s = schema.fiscal_year, schema.fiscal_year_setting
    rows = connection.execute(select(y, s).join(s, s.c.year == y.c.year).order_by(y.c.year))
    return [_year(row, is_first=i == 0) for i, row in enumerate(rows)]


def _year(row: Row[Any], *, is_first: bool) -> FiscalYear:
    values = row._mapping
    settings = {name: values[name] for name in Settings.model_fields}
    settings |= {name: bool(values[name]) for name in _FLAGS}
    return FiscalYear(
        year=values[schema.fiscal_year.c.year],
        state=values["state"],
        book_start_date=values["book_start_date"],
        is_opening_year=bool(values["is_opening_year"]),
        closed_business_on=values["closed_business_on"],
        is_first=is_first,
        settings=Settings.model_validate(settings),
    )


def last_year(connection: Connection) -> int | None:
    return connection.execute(select(func.max(schema.fiscal_year.c.year))).scalar()


def first_book_day(connection: Connection) -> date | None:
    """最初の年分の、帳簿の開始日。"""
    found = connection.execute(select(func.min(schema.fiscal_year.c.book_start_date))).scalar()
    return date.fromisoformat(found) if found else None


def insert(
    connection: Connection,
    year: int,
    settings: Settings,
    *,
    book_start_date: date,
    is_opening_year: bool,
) -> None:
    connection.execute(
        schema.fiscal_year.insert().values(
            year=year,
            state="OPEN",
            book_start_date=book_start_date.isoformat(),
            is_opening_year=int(is_opening_year),
        )
    )
    connection.execute(
        schema.fiscal_year_setting.insert().values(year=year, **setting_columns(settings))
    )


def update_closed_business(connection: Connection, year: int, day: date | None) -> None:
    t = schema.fiscal_year
    value = day.isoformat() if day else None
    connection.execute(t.update().where(t.c.year == year).values(closed_business_on=value))


def update_settings(connection: Connection, year: int, settings: Settings) -> None:
    t = schema.fiscal_year_setting
    connection.execute(t.update().where(t.c.year == year).values(**setting_columns(settings)))


def setting_columns(settings: Settings) -> dict[str, Any]:
    values = settings.model_dump(mode="json")
    values |= {name: int(values[name]) for name in _FLAGS}
    return values


def was_taxable_before(connection: Connection) -> bool:
    """帳簿の開始より前に課税事業者だった期間が、あると答えたか。取り消した答えを除く。"""
    t = schema.fiscal_year_confirmation
    answer = connection.execute(
        select(t.c.answer).where(t.c.code == "PRIOR_TAXABLE_PERIOD", t.c.invalidated_at.is_(None))
    ).scalar()
    return answer == "YES"
