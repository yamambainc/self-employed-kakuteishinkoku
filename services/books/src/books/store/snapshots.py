"""締めた決算と、そのときに保存した帳簿。"""

from service_platform.documents import StoredFile
from sqlalchemy import Connection, select

from books.store import documents, schema


def current_id(connection: Connection, year: int) -> str | None:
    """現在の版。締めていないか、締めを解除していれば None。"""
    s = schema.closing_snapshot
    return connection.execute(
        select(s.c.id).where(s.c.year == year, s.c.withdrawn_at.is_(None))
    ).scalar()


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
