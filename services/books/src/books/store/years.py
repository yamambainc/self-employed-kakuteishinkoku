"""年分と設定。"""

from datetime import date
from typing import Any, Literal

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


def exists(connection: Connection) -> bool:
    """年分を 1 つでも作ったか。"""
    return connection.execute(select(schema.fiscal_year.c.year).limit(1)).first() is not None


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


def numbers(connection: Connection) -> list[int]:
    """登録した年分。古い順。"""
    y = schema.fiscal_year
    return list(connection.execute(select(y.c.year).order_by(y.c.year)).scalars())


def update_state(connection: Connection, year: int, state: Literal["OPEN", "CLOSED"]) -> None:
    t = schema.fiscal_year
    connection.execute(t.update().where(t.c.year == year).values(state=state))


# 締めと解除の記録


def insert_event(
    connection: Connection,
    event_id: str,
    year: int,
    kind: Literal["CLOSE", "REOPEN"],
    *,
    reason: str | None,
    actor: str,
    occurred_at: str,
) -> None:
    connection.execute(
        schema.fiscal_year_event.insert().values(
            id=event_id, year=year, kind=kind, reason=reason, actor=actor, occurred_at=occurred_at
        )
    )


def reopen_reasons(connection: Connection, year: int) -> list[tuple[str, str]]:
    """締めを解除した日時と、理由。古い順。"""
    e = schema.fiscal_year_event
    rows = connection.execute(
        select(e.c.occurred_at, e.c.reason)
        .where(e.c.year == year, e.c.kind == "REOPEN")
        .order_by(e.c.occurred_at)
    )
    return [(occurred_at, reason) for occurred_at, reason in rows]
