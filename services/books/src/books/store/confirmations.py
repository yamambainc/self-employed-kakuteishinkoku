"""利用者だけが判断できる条件への答え。どの関数も、取り消した答えを除く。"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import Connection, select

from books.store import schema
from books.types.confirmations import Answer, Code


@dataclass(frozen=True)
class StoredAnswer:
    answer: Answer
    confirmed_at: str


def answers(connection: Connection, year: int) -> dict[Code, StoredAnswer]:
    t = schema.fiscal_year_confirmation
    return {
        r.code: StoredAnswer(r.answer, r.confirmed_at)
        for r in connection.execute(select(t).where(t.c.year == year, t.c.invalidated_at.is_(None)))
    }


def was_taxable_before(connection: Connection) -> bool:
    """帳簿の開始より前に課税事業者だった期間が、あると答えたか。"""
    t = schema.fiscal_year_confirmation
    answer = connection.execute(
        select(t.c.answer).where(t.c.code == "PRIOR_TAXABLE_PERIOD", t.c.invalidated_at.is_(None))
    ).scalar()
    return answer == "YES"


def insert(
    connection: Connection,
    confirmation_id: str,
    year: int,
    code: Code,
    answer: Answer,
    *,
    confirmed_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.fiscal_year_confirmation.insert().values(
            id=confirmation_id,
            year=year,
            code=code,
            answer=answer,
            confirmed_at=confirmed_at,
            actor=actor,
        )
    )


def invalidate(
    connection: Connection, year: int, codes: Collection[Code], *, invalidated_at: str
) -> None:
    t = schema.fiscal_year_confirmation
    connection.execute(
        t.update()
        .where(t.c.year == year, t.c.code.in_(codes), t.c.invalidated_at.is_(None))
        .values(invalidated_at=invalidated_at)
    )
