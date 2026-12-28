"""控除証明書や、前年までの申告書の控えの、登録と結び付け。"""

from service_platform.clock import now_utc
from service_platform.documents import StoredFile
from service_platform.files import Received
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found

from filing.store import documents as store
from filing.store import inputs, losses
from filing.types.documents import (
    Document,
    DocumentFields,
    DocumentList,
    LinkInput,
)
from filing.types.values import ReasonInput
from filing.usecase.context import Context
from filing.usecase.years import open_year


def list_documents(ctx: Context) -> DocumentList:
    """無効にしたものと、保存した書類を除く証憑。"""
    return DocumentList(items=store.registered(ctx.connection))


def get(ctx: Context, document_id: str) -> Document:
    found = store.find(ctx.connection, document_id)
    if found is None:
        raise not_found("証憑")
    return found


def get_file(ctx: Context, document_id: str) -> StoredFile:
    found = store.find_file(ctx.connection, document_id)
    if found is None:
        raise not_found("証憑")
    return found


def create(ctx: Context, received: Received, fields: DocumentFields) -> Document:
    document_id = store.insert_file(
        ctx.connection,
        received,
        ctx.actor,
        kind=fields.kind,
        received_as=fields.received_as,
    )
    if fields.link:
        link(ctx, document_id, fields.link)
    return get(ctx, document_id)


def _editable(ctx: Context, document_id: str) -> Document:
    found = get(ctx, document_id)
    if found.voided_at:
        raise conflict("document_voided", "無効にした証憑です")
    if found.kind == "GENERATED":
        raise conflict("document_is_managed", "保存した書類は、変更できません")
    return found


def link(ctx: Context, document_id: str, target: LinkInput) -> Document:
    found = _editable(ctx, document_id)
    if target.filing_input_id:
        if not inputs.is_registered(ctx.connection, target.filing_input_id):
            raise not_found("申告情報")
    elif (
        target.loss_carryover_id is None
        or losses.find(ctx.connection, target.loss_carryover_id) is None
    ):
        raise not_found("繰越損失")
    if any(
        (x.filing_input_id, x.loss_carryover_id)
        == (target.filing_input_id, target.loss_carryover_id)
        for x in found.links
    ):
        raise conflict("already_linked", "結び付け済みです")
    store.insert_link(
        ctx.connection,
        new_id(),
        document_id,
        target,
        linked_at=now_utc(),
        linked_by=ctx.actor,
    )
    return get(ctx, document_id)


def unlink(ctx: Context, document_id: str, link_id: str) -> Document:
    found = store.find_link(ctx.connection, document_id, link_id)
    if found is None:
        raise not_found("証憑の結び付け")
    if found.year is not None:
        # 確定した申告の根拠を、後から外さない
        open_year(ctx, found.year)
    store.unlink(ctx.connection, link_id, unlinked_at=now_utc(), unlinked_by=ctx.actor)
    return get(ctx, document_id)


def void(ctx: Context, document_id: str, data: ReasonInput) -> Document:
    if _editable(ctx, document_id).links:
        raise conflict(
            "document_linked", "申告情報に結び付いています。先に結び付けを外してください"
        )
    store.void(ctx.connection, document_id, voided_at=now_utc(), reason=data.reason)
    ctx.audit("document", document_id, "VOID", None, {"void_reason": data.reason})
    return get(ctx, document_id)
