from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from service_platform import documents as stored
from service_platform.files import receive
from service_platform.problems import unprocessable

from filing.api.deps import CommandsDep, IdempotencyKey, ReadContext, ServicesDep
from filing.types.documents import Document, DocumentFields, DocumentList, LinkInput
from filing.types.values import ReasonInput
from filing.usecase import documents

router = APIRouter(prefix="/documents", tags=["証憑"])


@router.post(
    "",
    operation_id="createDocument",
    summary="証憑の登録。申告情報か繰越損失を指定すると、結び付けも行う",
    status_code=201,
    response_model=Document,
)
def create(
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    received_as: Annotated[Literal["ELECTRONIC", "PAPER_COPY"], Form()],
    kind: Annotated[Literal["CERTIFICATE", "OTHER"], Form()] = "CERTIFICATE",
    filing_input_id: Annotated[str | None, Form()] = None,
    loss_carryover_id: Annotated[str | None, Form()] = None,
) -> Any:
    if filing_input_id and loss_carryover_id:
        raise unprocessable("invalid_link", "結び付ける先は、1 つだけ指定してください")
    target = (
        LinkInput(filing_input_id=filing_input_id, loss_carryover_id=loss_carryover_id)
        if filing_input_id or loss_carryover_id
        else None
    )
    fields = DocumentFields(kind=kind, received_as=received_as, link=target)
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


@router.get("", operation_id="listDocuments", summary="証憑の一覧")
def list_documents(ctx: ReadContext) -> DocumentList:
    return documents.list_documents(ctx)


@router.get(
    "/{document_id}/content",
    operation_id="getDocumentContent",
    summary="ファイルの取得",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def content(document_id: str, ctx: ReadContext, found: ServicesDep) -> StreamingResponse:
    return stored.stream(found.store, documents.get_file(ctx, document_id))


@router.post(
    "/{document_id}/links",
    operation_id="linkDocument",
    summary="申告情報か繰越損失への結び付け",
    status_code=201,
    response_model=Document,
)
def link(
    document_id: str,
    body: LinkInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: documents.link(ctx, document_id, body))


@router.delete(
    "/{document_id}/links/{link_id}", operation_id="unlinkDocument", summary="結び付けの取り消し"
)
def unlink(document_id: str, link_id: str, commands: CommandsDep) -> Document:
    return commands.write(lambda ctx: documents.unlink(ctx, document_id, link_id))


@router.post(
    "/{document_id}/void",
    operation_id="voidDocument",
    summary="証憑を無効にする",
    response_model=Document,
)
def void(
    document_id: str, body: ReasonInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: documents.void(ctx, document_id, body), status=200
    )
