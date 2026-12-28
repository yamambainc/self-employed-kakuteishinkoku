"""ZIP に入れる、証憑と帳簿のパスと説明。"""

from pathlib import PurePath
from typing import Final

from export_contract import File, Paths
from service_platform.export import Listing
from service_platform.files import EXTENSIONS

from books.store import exports as store
from books.store import snapshots, years
from books.store.exports import ExportedDocument, LinkedEntry
from books.usecase.context import Context

DIRECTORIES: Final = {
    "RECEIPT": "receipt",
    "INVOICE_ISSUED": "invoice-issued",
    "INVOICE_RECEIVED": "invoice-received",
}
LABELS: Final = {
    "RECEIPT": "領収書",
    "INVOICE_ISSUED": "発行した請求書",
    "INVOICE_RECEIVED": "受け取った請求書",
    "IMPORT_FILE": "取込元のファイル",
    "GENERATED": "帳簿",
    "CERTIFICATE": "証明書",
    "OTHER": "そのほか",
}
# 締めた年分に保存する帳簿の数。4 つの帳簿の、PDF と CSV
LEDGER_COUNT: Final = 8


def listing(ctx: Context) -> Listing:
    entries = store.linked_entries(ctx.connection)
    paths = Paths()
    files = [
        File(
            key=d.id,
            role="DOCUMENT",
            path=_path(d, paths),
            sha256=d.sha256,
            byte_size=d.byte_size,
            created_at=d.created_at,
            label=LABELS[d.kind],
            object_key=d.object_key,
            file_name=d.file_name,
            transaction_date=d.transaction_date,
            amount=d.amount,
            counterparty=d.partner_name,
            is_paper_copy=d.is_paper_copy,
            void_reason=d.void_reason,
            links=tuple(_entry(e) for e in entries.get(d.id, ())),
        )
        for d in store.documents(ctx.connection)
    ]
    return Listing(files, _notes(ctx))


def _path(d: ExportedDocument, paths: Paths) -> str:
    # 今有効なものだけが、種類ごとのディレクトリに見えるようにする
    head = "voided/" if d.void_reason is not None else ""
    extension = EXTENSIONS.get(d.media_type, "")
    if d.kind == "IMPORT_FILE" and d.source_id and d.source_name:
        source = paths.directory(d.source_id, d.source_name)
        return paths.file(f"{head}statements/{source}", f"{d.period_from}_{d.period_to}", extension)
    if d.kind == "GENERATED" and d.closed_year:
        directory = f"{head}ledgers/{d.closed_year}"
        if d.is_withdrawn:
            directory = f"{head}superseded/ledgers/{d.closed_year}/revision-{d.revision}"
        return paths.file(directory, PurePath(d.file_name).stem, extension)
    month = (d.transaction_date or "日付なし")[:7]
    if d.kind in DIRECTORIES and d.partner_id and d.partner_name:
        partner = paths.directory(d.partner_id, d.partner_name)
        return paths.file(
            f"{head}{DIRECTORIES[d.kind]}/{month}/{partner}",
            f"{d.transaction_date}_{d.amount}",
            extension,
        )
    return paths.file(f"{head}other/books/{month}", PurePath(d.file_name).stem, extension)


def _entry(entry: LinkedEntry) -> str:
    return f"{entry.entry_date} 仕訳 {entry.entry_no} {entry.description}"


def _notes(ctx: Context) -> list[str]:
    found = []
    for year in years.registered(ctx.connection):
        snapshot_id = snapshots.current_id(ctx.connection, year.year)
        if snapshot_id is None:
            found.append(f"{year.year} 年分は、決算を締めていないので、帳簿が入っていません。")
        elif len(snapshots.saved_ledgers(ctx.connection, snapshot_id)) < LEDGER_COUNT:
            found.append(
                f"{year.year} 年分は、保存できていない帳簿があります。"
                "決算の画面で「帳簿を保存する」を押してから、もう一度出力してください。"
            )
    return found
