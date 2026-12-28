"""締めた年分の帳簿を、ファイルにして保存する。"""

import io
from typing import Final, Literal

from service_platform.database import Database
from service_platform.documents import StoredFile
from service_platform.files import receive
from service_platform.objectstore import ObjectStore
from service_platform.problems import conflict
from service_platform.sheets import to_csv, to_pdf

from books.store import snapshots as store
from books.types.ledgers import LedgerName
from books.usecase import documents, ledgers
from books.usecase.context import Context

Format = Literal["pdf", "csv"]
NAMES: Final[tuple[LedgerName, ...]] = (
    "journal",
    "ledger",
    "receivable-ledger",
    "fixed-asset-register",
)
FORMATS: Final[tuple[Format, ...]] = ("pdf", "csv")


def render(ctx: Context, year: int, name: LedgerName, kind: Format) -> tuple[str, bytes]:
    """ファイル名と内容。"""
    sheet = ledgers.sheet(ctx, year, name)
    raw = to_pdf(sheet) if kind == "pdf" else to_csv(sheet)
    return ledgers.file_name(ctx, year, name, kind), raw


def save(database: Database, files_store: ObjectStore, actor: str, year: int) -> None:
    """現在の版の、まだ保存していない帳簿を保存する。"""
    with database.read() as connection:
        snapshot_id = store.current_id(connection, year)
        if snapshot_id is None:
            raise conflict("year_open", f"{year} 年分は締めていません")
        saved = store.saved_ledgers(connection, snapshot_id)
        files = [
            (name, kind, *render(Context(connection, actor), year, name, kind))
            for name in NAMES
            for kind in FORMATS
            if (name, kind) not in saved
        ]
    for name, kind, file_name, raw in files:
        with receive(io.BytesIO(raw), file_name) as received:
            files_store.put(received.object_key, received.body)
            with database.write() as connection:
                # 保存の間に締めを解除したら、古い内容を新しい版に付けない
                if store.current_id(connection, year) != snapshot_id:
                    return
                document_id = documents.insert_file(
                    Context(connection, actor),
                    received,
                    kind="GENERATED",
                    received_as="ELECTRONIC",
                )
                store.insert_ledger(
                    connection, snapshot_id, name=name, file_format=kind, document_id=document_id
                )


def saved_document(ctx: Context, year: int, name: LedgerName, kind: Format) -> StoredFile | None:
    """締めたときに保存した帳簿。"""
    return store.ledger_file(ctx.connection, year, name=name, file_format=kind)
