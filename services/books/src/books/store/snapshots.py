"""締めた決算と、そのときに保存した帳簿。"""

from dataclasses import dataclass
from typing import Any

from service_platform.documents import StoredFile
from sqlalchemy import Connection, Row, func, select

from books.store import documents, schema
from books.types.closing import SavedLedger


@dataclass(frozen=True)
class StoredSnapshot:
    id: str
    revision: int
    # 契約の形の JSON
    content: bytes
    created_at: str
    withdrawn_at: str | None


def current_id(connection: Connection, year: int) -> str | None:
    """現在の版。締めていないか、締めを解除していれば None。"""
    s = schema.closing_snapshot
    return connection.execute(
        select(s.c.id).where(s.c.year == year, s.c.withdrawn_at.is_(None))
    ).scalar()


def current(connection: Connection, year: int) -> StoredSnapshot | None:
    """現在の版。締めていないか、締めを解除していれば None。"""
    s = schema.closing_snapshot
    row = connection.execute(
        select(s).where(s.c.year == year, s.c.withdrawn_at.is_(None))
    ).one_or_none()
    return _snapshot(row) if row else None


def find(connection: Connection, snapshot_id: str) -> StoredSnapshot | None:
    """締めを解除した版も返す。"""
    s = schema.closing_snapshot
    row = connection.execute(select(s).where(s.c.id == snapshot_id)).one_or_none()
    return _snapshot(row) if row else None


def registered(connection: Connection, year: int) -> list[StoredSnapshot]:
    """締めを解除した版も含む、すべての版。新しい順。"""
    s = schema.closing_snapshot
    rows = connection.execute(select(s).where(s.c.year == year).order_by(s.c.revision.desc()))
    return [_snapshot(r) for r in rows]


def _snapshot(row: Row[Any]) -> StoredSnapshot:
    return StoredSnapshot(
        id=row.id,
        revision=row.revision,
        content=bytes(row.content),
        created_at=row.created_at,
        withdrawn_at=row.withdrawn_at,
    )


def insert(
    connection: Connection,
    snapshot_id: str,
    year: int,
    *,
    contract_version: str,
    content: bytes,
    content_sha256: str,
    created_at: str,
    actor: str,
) -> StoredSnapshot:
    """year の次の版として登録する。"""
    s = schema.closing_snapshot
    last = connection.execute(select(func.max(s.c.revision)).where(s.c.year == year)).scalar()
    revision = (last or 0) + 1
    connection.execute(
        s.insert().values(
            id=snapshot_id,
            year=year,
            revision=revision,
            contract_version=contract_version,
            content=content,
            content_sha256=content_sha256,
            created_at=created_at,
            actor=actor,
        )
    )
    return StoredSnapshot(snapshot_id, revision, content, created_at, None)


def withdraw(connection: Connection, year: int, withdrawn_at: str) -> None:
    """現在の版を、締めを解除したものにする。"""
    s = schema.closing_snapshot
    connection.execute(
        s.update()
        .where(s.c.year == year, s.c.withdrawn_at.is_(None))
        .values(withdrawn_at=withdrawn_at)
    )


# 保存した帳簿


def ledgers(connection: Connection, snapshot_id: str) -> list[SavedLedger]:
    """名前と形式の順。"""
    g = schema.closing_ledger
    rows = connection.execute(
        select(g).where(g.c.snapshot_id == snapshot_id).order_by(g.c.name, g.c.format)
    )
    return [SavedLedger(name=r.name, format=r.format, document_id=r.document_id) for r in rows]


def saved_ledgers(connection: Connection, snapshot_id: str) -> set[tuple[str, str]]:
    """保存した帳簿の、名前と形式。"""
    g = schema.closing_ledger
    rows = connection.execute(select(g).where(g.c.snapshot_id == snapshot_id))
    return {(r.name, r.format) for r in rows}


def insert_ledger(
    connection: Connection, snapshot_id: str, *, name: str, file_format: str, document_id: str
) -> None:
    connection.execute(
        schema.closing_ledger.insert().values(
            snapshot_id=snapshot_id, name=name, format=file_format, document_id=document_id
        )
    )


def ledger_file(
    connection: Connection, year: int, *, name: str, file_format: str
) -> StoredFile | None:
    """現在の版の、保存した帳簿。"""
    g, s, d = schema.closing_ledger, schema.closing_snapshot, schema.document
    row = connection.execute(
        select(d)
        .join(g, g.c.document_id == d.c.id)
        .join(s, s.c.id == g.c.snapshot_id)
        .where(
            s.c.year == year,
            s.c.withdrawn_at.is_(None),
            g.c.name == name,
            g.c.format == file_format,
        )
    ).one_or_none()
    return documents.file_of(row) if row else None
