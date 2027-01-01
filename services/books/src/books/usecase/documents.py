"""証憑の登録、検索、結び付け、無効化。"""

from typing import Any

from service_platform.clock import now_utc
from service_platform.documents import StoredFile
from service_platform.files import Received
from service_platform.problems import conflict, not_found, unprocessable
from service_platform.tables import SEARCHABLE_KINDS

from books.store import documents as store
from books.store import partners
from books.types.documents import (
    Document,
    DocumentFields,
    DocumentLinkInput,
    DocumentPage,
    DocumentPatch,
    DocumentQuery,
)
from books.types.values import VoidInput
from books.usecase import journal
from books.usecase.context import Context


def insert_file(ctx: Context, received: Received, **values: Any) -> str:
    """保管したファイルを指す行を作る。"""
    return store.insert_file(ctx.connection, received, ctx.actor, **values)


def create(ctx: Context, received: Received, fields: DocumentFields) -> Document:
    values = {
        "transaction_date": fields.transaction_date.isoformat()
        if fields.transaction_date
        else None,
        "amount": fields.amount,
        "counterparty": fields.partner_id,
    }
    _check(ctx, fields.kind, values)
    document_id = insert_file(
        ctx, received, kind=fields.kind, received_as=fields.received_as, **values
    )
    if fields.journal_entry_id:
        _link(ctx, document_id, fields.journal_entry_id)
    return get(ctx, document_id)


def _check(ctx: Context, kind: str, values: dict[str, Any]) -> None:
    names = {"transaction_date": "取引日", "amount": "金額", "counterparty": "取引先"}
    pointers = {"counterparty": "partner_id"}
    if kind in SEARCHABLE_KINDS:
        missing = [n for n in names if values[n] is None]
        if missing:
            raise unprocessable(
                "search_fields_required",
                "領収書と請求書には、取引日、金額、取引先が要ります",
                [(f"/{pointers.get(n, n)}", f"{names[n]}を入力してください") for n in missing],
            )
    partner_id = values["counterparty"]
    if partner_id and not partners.known_ids(ctx.connection, [partner_id]):
        raise unprocessable(
            "unknown_partner",
            "取引先を選んでください",
            [("/partner_id", "登録していない取引先です")],
        )


def _find(ctx: Context, document_id: str) -> store.StoredDocument:
    found = store.find(ctx.connection, document_id)
    if found is None:
        raise not_found("証憑")
    return found


def file(ctx: Context, document_id: str) -> StoredFile:
    """保管したファイルの場所と名前。"""
    return _find(ctx, document_id).file


def get(ctx: Context, document_id: str) -> Document:
    _find(ctx, document_id)
    return store.load(ctx.connection, [document_id])[0]


def search(ctx: Context, query: DocumentQuery, cursor: str | None, limit: int) -> DocumentPage:
    """取込元のファイルを除く証憑を、取引日の順に返す。"""
    return store.search(ctx.connection, query, cursor, limit)


def _editable(ctx: Context, document_id: str) -> store.StoredDocument:
    found = _find(ctx, document_id)
    if found.voided_at:
        raise conflict("document_voided", "無効にした証憑です")
    if found.kind in ("IMPORT_FILE", "GENERATED"):
        raise conflict("document_is_managed", "取込元のファイルと保存した帳簿は、変更できません")
    return found


def update(ctx: Context, document_id: str, patch: DocumentPatch) -> Document:
    before = _editable(ctx, document_id)
    sent = patch.model_dump(mode="json", exclude_unset=True)
    if "partner_id" in sent:
        sent["counterparty"] = sent.pop("partner_id")
    current: dict[str, Any] = {
        "transaction_date": before.transaction_date,
        "amount": before.amount,
        "counterparty": before.partner_id,
    }
    values = {**current, **sent}
    _check(ctx, before.kind, values)
    store.update(
        ctx.connection,
        document_id,
        transaction_date=values["transaction_date"],
        amount=values["amount"],
        partner_id=values["counterparty"],
    )
    ctx.audit("document", document_id, "UPDATE", current, values)
    return get(ctx, document_id)


def void(ctx: Context, document_id: str, data: VoidInput) -> Document:
    _editable(ctx, document_id)
    if get(ctx, document_id).links:
        raise conflict("document_linked", "仕訳に結び付いています。先に結び付けを外してください")
    store.void(ctx.connection, document_id, voided_at=now_utc(), reason=data.reason)
    ctx.audit("document", document_id, "VOID", None, {"void_reason": data.reason})
    return get(ctx, document_id)


def link(ctx: Context, document_id: str, data: DocumentLinkInput) -> Document:
    _editable(ctx, document_id)
    _link(ctx, document_id, data.journal_entry_id)
    return get(ctx, document_id)


def _link(ctx: Context, document_id: str, journal_entry_id: str) -> None:
    entry = journal.get_entry(ctx, journal_entry_id)
    if entry.kind == "REVERSAL" or entry.reversed_by:
        raise conflict("already_reversed", "打ち消された仕訳には結び付けられません")
    journal.link_documents(ctx, entry.id, [document_id])


def unlink(ctx: Context, document_id: str, link_id: str) -> Document:
    is_changed = store.unlink(
        ctx.connection, document_id, link_id, unlinked_at=now_utc(), unlinked_by=ctx.actor
    )
    if not is_changed:
        raise not_found("証憑の結び付け")
    return get(ctx, document_id)
