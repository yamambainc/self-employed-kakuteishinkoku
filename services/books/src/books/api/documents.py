from datetime import date
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from service_platform.files import INLINE_TYPES, receive
from service_platform.problems import Problem

from books.api.deps import (
    PAGE_LIMIT,
    Amount,
    CommandsDep,
    Cursor,
    IdempotencyKey,
    Limit,
    ReadContext,
    ServicesDep,
)
from books.usecase import documents
from books.usecase.values import MAX_AMOUNT, VoidInput

router = APIRouter(prefix="/documents", tags=["証憑"])


@router.post(
    "",
    operation_id="createDocument",
    summary="証憑の登録",
    status_code=201,
    response_model=documents.Document,
)
def create(
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    kind: Annotated[documents.UserKind, Form()],
    received_as: Annotated[documents.ReceivedAs, Form()],
    transaction_date: Annotated[date | None, Form()] = None,
    amount: Annotated[int | None, Form(ge=0, le=MAX_AMOUNT)] = None,
    partner_id: Annotated[str | None, Form()] = None,
) -> Any:
    fields = documents.DocumentFields(
        kind=kind,
        received_as=received_as,
        transaction_date=transaction_date,
        amount=amount,
        partner_id=partner_id,
    )
    with receive(file.file, file.filename) as received:
        if not commands.is_replay(idempotency_key):
            commands.rehearse(lambda ctx: documents.create(ctx, received, fields))
            commands.services.store.put(received.object_key, received.body)
        return commands.post(
            idempotency_key,
            fields,
            lambda ctx: documents.create(ctx, received, fields),
            parts=(received.sha256, received.file_name),
        )


@router.get("", operation_id="listDocuments", summary="証憑の検索")
def search(
    ctx: ReadContext,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    min_amount: Amount = None,
    max_amount: Amount = None,
    partner_id: str | None = None,
    linked: bool | None = None,
    voided: bool = False,
    cursor: Cursor = None,
    limit: Limit = PAGE_LIMIT,
) -> documents.DocumentPage:
    query = documents.DocumentQuery(
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        partner_id=partner_id,
        linked=linked,
        voided=voided,
    )
    return documents.search(ctx, query, cursor, limit)


@router.get("/{document_id}", operation_id="getDocument", summary="証憑の取得")
def get(document_id: str, ctx: ReadContext) -> documents.Document:
    return documents.get(ctx, document_id)


@router.patch("/{document_id}", operation_id="updateDocument", summary="検索項目の変更")
def update(
    document_id: str, body: documents.DocumentPatch, commands: CommandsDep
) -> documents.Document:
    return commands.write(lambda ctx: documents.update(ctx, document_id, body))


@router.get(
    "/{document_id}/content",
    operation_id="getDocumentContent",
    summary="ファイルの取得",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def content(document_id: str, ctx: ReadContext, found: ServicesDep) -> StreamingResponse:
    row = documents.row(ctx, document_id)
    try:
        body = found.store.read(row.object_key)
    except FileNotFoundError as error:
        raise Problem(404, "file_missing", "証憑のファイルが、保管場所にありません") from error
    placement = "inline" if row.media_type in INLINE_TYPES else "attachment"
    return StreamingResponse(
        body,
        media_type=row.media_type,
        headers={
            "Content-Disposition": f"{placement}; filename*=UTF-8''{quote(row.file_name, safe='')}",
            "Content-Length": str(row.byte_size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post(
    "/{document_id}/links",
    operation_id="linkDocument",
    summary="仕訳への結び付け",
    status_code=201,
    response_model=documents.Document,
)
def link(
    document_id: str,
    body: documents.LinkInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: documents.link(ctx, document_id, body))


@router.delete(
    "/{document_id}/links/{link_id}", operation_id="unlinkDocument", summary="結び付けの取り消し"
)
def unlink(document_id: str, link_id: str, commands: CommandsDep) -> documents.Document:
    return commands.write(lambda ctx: documents.unlink(ctx, document_id, link_id))


@router.post(
    "/{document_id}/void",
    operation_id="voidDocument",
    summary="証憑を無効にする",
    response_model=documents.Document,
)
def void(
    document_id: str,
    body: VoidInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: documents.void(ctx, document_id, body), status=200
    )
