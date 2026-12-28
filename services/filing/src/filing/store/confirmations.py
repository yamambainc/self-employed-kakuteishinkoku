"""利用者だけが判断できる条件への答え。どの関数も、取り消した答えを除く。"""

from collections.abc import Collection

from sqlalchemy import Connection, select

from filing.store import schema
from filing.types.confirmations import Answer, Code


def answers(connection: Connection, year: int) -> dict[Code, Answer]:
    t = schema.filing_year_confirmation
    return {
        r.code: r.answer
        for r in connection.execute(
            select(t.c.code, t.c.answer).where(t.c.year == year, t.c.invalidated_at.is_(None))
        )
    }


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
        schema.filing_year_confirmation.insert().values(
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
) -> list[Code]:
    """答えを取り消し、取り消したものを返す。"""
    t = schema.filing_year_confirmation
    where = (t.c.year == year, t.c.code.in_(codes), t.c.invalidated_at.is_(None))
    found = list(connection.execute(select(t.c.code).where(*where)).scalars())
    connection.execute(t.update().where(*where).values(invalidated_at=invalidated_at))
    return found
