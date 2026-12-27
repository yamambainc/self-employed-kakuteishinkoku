"""締めた年分の帳簿を、ファイルにして保存する。"""

import io
from typing import Final, Literal

from service_platform.files import receive
from service_platform.problems import conflict
from service_platform.sheets import to_csv, to_pdf
from sqlalchemy import Connection, Row, select

from books.services import Services
from books.store import schema
from books.usecase import documents, ledgers
from books.usecase.context import Context

Format = Literal["pdf", "csv"]
NAMES: Final[tuple[ledgers.LedgerName, ...]] = (
    "journal",
    "ledger",
    "receivable-ledger",
    "fixed-asset-register",
)
FORMATS: Final[tuple[Format, ...]] = ("pdf", "csv")


def render(ctx: Context, year: int, name: ledgers.LedgerName, kind: Format) -> tuple[str, bytes]:
    """ファイル名と内容。"""
    sheet = ledgers.sheet(ctx, year, name)
    raw = to_pdf(sheet) if kind == "pdf" else to_csv(sheet)
    return ledgers.file_name(ctx, year, name, kind), raw


def save(services: Services, actor: str, year: int) -> None:
    """現在の版の、まだ保存していない帳簿を保存する。"""
    with services.database.read() as connection:
        snapshot_id = _current(connection, year)
        if snapshot_id is None:
            raise conflict("year_open", f"{year} 年分は締めていません")
        g = schema.closing_ledger
        saved = {
            (r.name, r.format)
            for r in connection.execute(select(g).where(g.c.snapshot_id == snapshot_id))
        }
        files = [
            (name, kind, *render(Context(connection, actor), year, name, kind))
            for name in NAMES
            for kind in FORMATS
            if (name, kind) not in saved
        ]
    for name, kind, file_name, raw in files:
        with receive(io.BytesIO(raw), file_name) as received:
            services.store.put(received.object_key, received.body)
            with services.database.write() as connection:
                # 保存の間に締めを解除したら、古い内容を新しい版に付けない
                if _current(connection, year) != snapshot_id:
                    return
                document_id = documents.insert_file(
                    Context(connection, actor),
                    received,
                    kind="GENERATED",
                    received_as="ELECTRONIC",
                )
                connection.execute(
                    schema.closing_ledger.insert().values(
                        snapshot_id=snapshot_id, name=name, format=kind, document_id=document_id
                    )
                )


def _current(connection: Connection, year: int) -> str | None:
    s = schema.closing_snapshot
    return connection.execute(
        select(s.c.id).where(s.c.year == year, s.c.withdrawn_at.is_(None))
    ).scalar()


def saved_document(
    ctx: Context, year: int, name: ledgers.LedgerName, kind: Format
) -> Row[tuple[object, ...]] | None:
    """締めたときに保存した帳簿。"""
    g, s, d = schema.closing_ledger, schema.closing_snapshot, schema.document
    return ctx.connection.execute(
        select(d)
        .join(g, g.c.document_id == d.c.id)
        .join(s, s.c.id == g.c.snapshot_id)
        .where(s.c.year == year, s.c.withdrawn_at.is_(None), g.c.name == name, g.c.format == kind)
    ).one_or_none()
