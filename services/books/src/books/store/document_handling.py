"""証憑のファイルが無い経費の扱い。"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Connection, and_, exists, func, select

from books.store import schema
from books.types.document_handling import DocumentStatus, Handling

# 条件。どれも、問い合わせの journal_entry の行について調べる


def has_document() -> ColumnElement[bool]:
    """有効な証憑が結び付いているか。"""
    e, k, d = schema.journal_entry, schema.document_link, schema.document
    return exists().where(
        k.c.journal_entry_id == e.c.id,
        k.c.unlinked_at.is_(None),
        d.c.id == k.c.document_id,
        d.c.voided_at.is_(None),
    )


def _is_required() -> ColumnElement[bool]:
    """証憑の要る、経費の仕訳か。決算の仕訳、反対仕訳、打ち消した仕訳を除く。"""
    e, x, a = schema.journal_entry, schema.journal_line, schema.account
    other = e.alias()
    return and_(
        e.c.state == "POSTED",
        e.c.kind == "NORMAL",
        ~exists().where(other.c.reverses_entry_id == e.c.id),
        exists().where(
            x.c.entry_id == e.c.id, a.c.code == x.c.account_code, a.c.category == "EXPENSE"
        ),
    )


def has_status(status: DocumentStatus) -> ColumnElement[bool]:
    h, e = schema.document_handling, schema.journal_entry
    if status == "ATTACHED":
        return has_document()
    if status == "NOT_REQUIRED":
        return and_(~has_document(), ~_is_required())
    answered = exists().where(h.c.entry_id == e.c.id)
    return and_(
        _is_required(),
        ~has_document(),
        ~answered if status == "UNDECIDED" else answered.where(h.c.handling == status),
    )


# 参照


@dataclass(frozen=True)
class StoredHandling:
    handling: Handling
    reason: str | None


def undecided_count(connection: Connection, year: int) -> int:
    """ファイルが無く、扱いも決まっていない、経費の仕訳の数。"""
    e = schema.journal_entry
    return connection.execute(
        select(func.count()).select_from(e).where(e.c.year == year, has_status("UNDECIDED"))
    ).scalar_one()


def without_document(connection: Connection, entry_ids: Collection[str]) -> set[str]:
    """entry_ids のうち、証憑が要り、ファイルが無い仕訳。"""
    e = schema.journal_entry
    return set(
        connection.execute(
            select(e.c.id).where(e.c.id.in_(entry_ids), _is_required(), ~has_document())
        ).scalars()
    )


def years(connection: Connection, entry_ids: Collection[str]) -> dict[str, int]:
    """仕訳ごとの年分。"""
    e = schema.journal_entry
    return {
        r.id: r.year
        for r in connection.execute(
            select(e.c.id, e.c.year).where(e.c.id.in_(entry_ids), e.c.state == "POSTED")
        )
    }


def registered(connection: Connection, entry_ids: Collection[str]) -> dict[str, StoredHandling]:
    h = schema.document_handling
    return {
        r.entry_id: StoredHandling(r.handling, r.reason)
        for r in connection.execute(select(h).where(h.c.entry_id.in_(entry_ids)))
    }


# 登録と変更


def insert(
    connection: Connection,
    entry_id: str,
    value: StoredHandling,
    *,
    decided_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.document_handling.insert().values(
            entry_id=entry_id,
            handling=value.handling,
            reason=value.reason,
            decided_at=decided_at,
            actor=actor,
        )
    )


def update(
    connection: Connection,
    entry_id: str,
    value: StoredHandling,
    *,
    decided_at: str,
    actor: str,
) -> None:
    h = schema.document_handling
    connection.execute(
        h.update()
        .where(h.c.entry_id == entry_id)
        .values(handling=value.handling, reason=value.reason, decided_at=decided_at, actor=actor)
    )


def delete(connection: Connection, entry_id: str) -> None:
    h = schema.document_handling
    connection.execute(h.delete().where(h.c.entry_id == entry_id))
