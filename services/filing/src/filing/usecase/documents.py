"""控除証明書や、前年までの申告書の控えの、登録と結び付け。"""

from collections import defaultdict
from typing import Any, Literal, Self

from pydantic import model_validator
from service_platform import documents as stored
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.files import INLINE_TYPES, Received
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found
from sqlalchemy import Row, select

from filing.store import schema
from filing.usecase.context import Context
from filing.usecase.values import ReasonInput
from filing.usecase.years import open_year


class DocumentRef(Output):
    id: str
    file_name: str
    can_preview: bool


class DocumentLink(Output):
    id: str
    filing_input_id: str | None
    loss_carryover_id: str | None


class Document(DocumentRef):
    kind: Literal["CERTIFICATE", "OTHER", "GENERATED"]
    received_as: Literal["ELECTRONIC", "PAPER_COPY"]
    media_type: str
    byte_size: int
    created_at: str
    voided_at: str | None
    links: list[DocumentLink]


class DocumentList(Output):
    items: list[Document]


class LinkInput(Input):
    """申告情報か繰越損失の、どちらか 1 つを指す。"""

    filing_input_id: str | None = None
    loss_carryover_id: str | None = None

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.filing_input_id is None) == (self.loss_carryover_id is None):
            raise ValueError("結び付ける先を 1 つ指定してください")
        return self


class DocumentFields(Input):
    kind: Literal["CERTIFICATE", "OTHER"]
    received_as: Literal["ELECTRONIC", "PAPER_COPY"]
    link: LinkInput | None = None


def list_documents(ctx: Context) -> DocumentList:
    """無効にしたものと、保存した書類を除く証憑。"""
    d = schema.document
    rows = ctx.connection.execute(
        select(d).where(d.c.voided_at.is_(None), d.c.kind != "GENERATED").order_by(d.c.id)
    ).all()
    return DocumentList(items=_load(ctx, rows))


def row(ctx: Context, document_id: str) -> Row[Any]:
    d = schema.document
    found = ctx.connection.execute(select(d).where(d.c.id == document_id)).one_or_none()
    if found is None:
        raise not_found("証憑")
    return found


def get(ctx: Context, document_id: str) -> Document:
    return _load(ctx, [row(ctx, document_id)])[0]


def _load(ctx: Context, rows: Any) -> list[Document]:
    k = schema.document_link
    links: dict[str, list[DocumentLink]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(k)
        .where(k.c.document_id.in_([r.id for r in rows]), k.c.unlinked_at.is_(None))
        .order_by(k.c.id)
    ):
        links[r.document_id].append(
            DocumentLink(
                id=r.id,
                filing_input_id=r.filing_input_id,
                loss_carryover_id=r.loss_carryover_id,
            )
        )
    return [
        Document(
            **_ref(r).model_dump(),
            kind=r.kind,
            received_as=r.received_as,
            media_type=r.media_type,
            byte_size=r.byte_size,
            created_at=r.created_at,
            voided_at=r.voided_at,
            links=links[r.id],
        )
        for r in rows
    ]


def _ref(r: Row[Any]) -> DocumentRef:
    return DocumentRef(id=r.id, file_name=r.file_name, can_preview=r.media_type in INLINE_TYPES)


def linked(ctx: Context, targets: list[str]) -> dict[str, list[DocumentRef]]:
    """申告情報か繰越損失の ID ごとの、結び付いた証憑。"""
    d, k = schema.document, schema.document_link
    found: dict[str, list[DocumentRef]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(d, k.c.filing_input_id, k.c.loss_carryover_id)
        .join(k, k.c.document_id == d.c.id)
        .where(
            k.c.unlinked_at.is_(None),
            k.c.filing_input_id.in_(targets) | k.c.loss_carryover_id.in_(targets),
        )
        .order_by(k.c.id)
    ):
        found[r.filing_input_id or r.loss_carryover_id].append(_ref(r))
    return found


def create(ctx: Context, received: Received, fields: DocumentFields) -> Document:
    document_id = stored.insert(
        ctx.connection,
        schema.document,
        received,
        ctx.actor,
        kind=fields.kind,
        received_as=fields.received_as,
    )
    if fields.link:
        link(ctx, document_id, fields.link)
    return get(ctx, document_id)


def _editable(ctx: Context, document_id: str) -> Row[Any]:
    found = row(ctx, document_id)
    if found.voided_at:
        raise conflict("document_voided", "無効にした証憑です")
    if found.kind == "GENERATED":
        raise conflict("document_is_managed", "保存した書類は、変更できません")
    return found


def link(ctx: Context, document_id: str, target: LinkInput) -> Document:
    _editable(ctx, document_id)
    c, k = ctx.connection, schema.document_link
    values = target.model_dump()
    if target.filing_input_id:
        i = schema.filing_input
        if not c.execute(select(i.c.id).where(i.c.id == target.filing_input_id)).first():
            raise not_found("申告情報")
    else:
        x = schema.loss_carryover
        where = (x.c.id == target.loss_carryover_id, x.c.voided_at.is_(None))
        if not c.execute(select(x.c.id).where(*where)).first():
            raise not_found("繰越損失")
    if any(
        (x.filing_input_id, x.loss_carryover_id) == tuple(values.values())
        for x in get(ctx, document_id).links
    ):
        raise conflict("already_linked", "結び付け済みです")
    c.execute(
        k.insert().values(
            id=new_id(),
            document_id=document_id,
            linked_at=now_utc(),
            linked_by=ctx.actor,
            **values,
        )
    )
    return get(ctx, document_id)


def unlink(ctx: Context, document_id: str, link_id: str) -> Document:
    k, i = schema.document_link, schema.filing_input
    found = ctx.connection.execute(
        select(k.c.id, i.c.year)
        .outerjoin(i, i.c.id == k.c.filing_input_id)
        .where(k.c.id == link_id, k.c.document_id == document_id, k.c.unlinked_at.is_(None))
    ).one_or_none()
    if found is None:
        raise not_found("証憑の結び付け")
    if found.year is not None:
        # 確定した申告の根拠を、後から外さない
        open_year(ctx, found.year)
    _unlink(ctx, k.c.id == link_id)
    return get(ctx, document_id)


def unlink_target(ctx: Context, target_id: str) -> None:
    """消した申告情報や繰越損失から、証憑を外す。"""
    k = schema.document_link
    _unlink(ctx, (k.c.filing_input_id == target_id) | (k.c.loss_carryover_id == target_id))


def _unlink(ctx: Context, where: Any) -> None:
    k = schema.document_link
    ctx.connection.execute(
        k.update()
        .where(where, k.c.unlinked_at.is_(None))
        .values(unlinked_at=now_utc(), unlinked_by=ctx.actor)
    )


def void(ctx: Context, document_id: str, data: ReasonInput) -> Document:
    _editable(ctx, document_id)
    if get(ctx, document_id).links:
        raise conflict(
            "document_linked", "申告情報に結び付いています。先に結び付けを外してください"
        )
    d = schema.document
    ctx.connection.execute(
        d.update().where(d.c.id == document_id).values(voided_at=now_utc(), void_reason=data.reason)
    )
    ctx.audit("document", document_id, "VOID", None, {"void_reason": data.reason})
    return get(ctx, document_id)
