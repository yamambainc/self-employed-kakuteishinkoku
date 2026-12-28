"""申告の年分と設定。"""

from collections.abc import Iterable
from typing import Literal

from sqlalchemy import Connection, select

from filing.store import schema
from filing.types.years import FilingYear, IncomeKind, YearSettings


def registered(connection: Connection) -> list[FilingYear]:
    """古い順。"""
    y, s, k = schema.filing_year, schema.filing_year_setting, schema.filing_year_income_kind
    kinds: dict[int, list[IncomeKind]] = {}
    for row in connection.execute(select(k)):
        kinds.setdefault(row.year, []).append(row.kind)
    return [
        FilingYear(
            year=row.year,
            state=row.state,
            active_import_id=row.active_import_id,
            settings=YearSettings(
                electronic_books=row.electronic_books,
                income_kinds=sorted(kinds.get(row.year, []), key=schema.INCOME_KINDS.index),
            ),
        )
        for row in connection.execute(
            select(y, s.c.electronic_books).join(s, s.c.year == y.c.year).order_by(y.c.year)
        )
    ]


def exists(connection: Connection) -> bool:
    """年分を 1 つでも作ったか。"""
    return connection.execute(select(schema.filing_year.c.year).limit(1)).first() is not None


def insert(connection: Connection, year: int, settings: YearSettings) -> None:
    connection.execute(schema.filing_year.insert().values(year=year, state="OPEN"))
    connection.execute(
        schema.filing_year_setting.insert().values(
            year=year, electronic_books=settings.electronic_books
        )
    )
    _insert_kinds(connection, year, settings.income_kinds)


def update_settings(connection: Connection, year: int, settings: YearSettings) -> None:
    s, k = schema.filing_year_setting, schema.filing_year_income_kind
    connection.execute(
        s.update().where(s.c.year == year).values(electronic_books=settings.electronic_books)
    )
    connection.execute(k.delete().where(k.c.year == year))
    _insert_kinds(connection, year, settings.income_kinds)


def _insert_kinds(connection: Connection, year: int, kinds: Iterable[IncomeKind]) -> None:
    for kind in dict.fromkeys(kinds):
        connection.execute(schema.filing_year_income_kind.insert().values(year=year, kind=kind))


def update_state(connection: Connection, year: int, state: Literal["OPEN", "FINALIZED"]) -> None:
    y = schema.filing_year
    connection.execute(y.update().where(y.c.year == year).values(state=state))


def update_active_import(connection: Connection, year: int, import_id: str) -> None:
    """計算に使う決算を変える。"""
    y = schema.filing_year
    connection.execute(y.update().where(y.c.year == year).values(active_import_id=import_id))
