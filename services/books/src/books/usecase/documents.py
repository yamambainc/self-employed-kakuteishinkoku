"""証憑の登録、検索、結び付け、無効化。"""

from collections import defaultdict
from datetime import date
from typing import Any, Literal

from pydantic import Field
from service_platform import paging
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.files import INLINE_TYPES, Received
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from service_platform.tables import SEARCHABLE_KINDS
from sqlalchemy import ColumnElement, Row, exists, func, select

from books.store import schema
from books.usecase import journal
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT, VoidInput

UserKind = Literal["RECEIPT", "INVOICE_ISSUED", "INVOICE_RECEIVED", "OTHER"]
Kind = Literal[
    "RECEIPT",
    "INVOICE_ISSUED",
    "INVOICE_RECEIVED",
    "IMPORT_FILE",
    "CERTIFICATE",
    "GENERATED",
    "OTHER",
]
ReceivedAs = Literal["ELECTRONIC", "PAPER_COPY"]


class DocumentFields(Input):
    kind: UserKind
    received_as: ReceivedAs
    transaction_date: date | None = Field(default=None, strict=False)
    amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    partner_id: str | None = None


class DocumentPatch(Input):
    transaction_date: date | None = Field(default=None, strict=False)
    amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    partner_id: str | None = None


class DocumentLink(Output):
    id: str
    entry: journal.EntryRef
    entry_date: date
    description: str


class Document(Output):
    id: str
    kind: Kind
    received_as: ReceivedAs
    file_name: str
    media_type: str
    byte_size: int
    transaction_date: date | None
    amount: int | None
    partner_id: str | None
    partner_name: str | None
    created_at: str
    voided_at: str | None
    void_reason: str | None
    can_preview: bool
    # 同じ内容のファイルを、ほかにも登録しているか
    has_same_file: bool
    # 打ち消されていない仕訳との結び付け
    links: list[DocumentLink]


class DocumentPage(paging.Page):
    items: list[Document]


class DocumentQuery(Input):
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    partner_id: str | None = None
    linked: bool | None = None
    voided: bool = False


def insert_file(ctx: Context, received: Received, **values: Any) -> str:
    """保管したファイルを指す行を作る。"""
    document_id = new_id()
    ctx.connection.execute(
        schema.document.insert().values(
            id=document_id,
            object_key=received.object_key,
            sha256=received.sha256,
            file_name=received.file_name,
            media_type=received.media_type,
            byte_size=received.byte_size,
            created_at=now_utc(),
            actor=ctx.actor,
            **values,
        )
    )
    return document_id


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
    p = schema.partner
    if (
        values["counterparty"]
        and not ctx.connection.execute(
            select(p.c.id).where(p.c.id == values["counterparty"])
        ).first()
    ):
        raise unprocessable(
            "unknown_partner",
            "取引先を選んでください",
            [("/partner_id", "登録していない取引先です")],
        )


def has_link() -> ColumnElement[bool]:
    """打ち消されていない仕訳に結び付いているか。

    訂正や取り消しで打ち消した仕訳にも、結び付けは履歴として残る。
    """
    d, k, e = schema.document, schema.document_link, schema.journal_entry
    return exists().where(
        k.c.document_id == d.c.id,
        k.c.unlinked_at.is_(None),
        ~exists().where(e.c.reverses_entry_id == k.c.journal_entry_id),
    )


def row(ctx: Context, document_id: str) -> Row[Any]:
    d = schema.document
    found = ctx.connection.execute(select(d).where(d.c.id == document_id)).one_or_none()
    if found is None:
        raise not_found("証憑")
    return found


def get(ctx: Context, document_id: str) -> Document:
    row(ctx, document_id)
    return load(ctx, [document_id])[0]


def load(ctx: Context, ids: list[str]) -> list[Document]:
    c = ctx.connection
    d, k, e, p = schema.document, schema.document_link, schema.journal_entry, schema.partner
    reversal = e.alias()
    links: dict[str, list[DocumentLink]] = defaultdict(list)
    for r in c.execute(
        select(k.c.id.label("link_id"), k.c.document_id, e)
        .join(e, e.c.id == k.c.journal_entry_id)
        .where(
            k.c.document_id.in_(ids),
            k.c.unlinked_at.is_(None),
            ~exists().where(reversal.c.reverses_entry_id == e.c.id),
        )
        .order_by(e.c.entry_date, e.c.entry_no)
    ):
        links[r.document_id].append(
            DocumentLink(
                id=r.link_id,
                entry=journal.EntryRef(id=r.id, entry_no=r.entry_no),
                entry_date=r.entry_date,
                description=r.description,
            )
        )
    twin = d.alias()
    has_same_file = exists().where(
        twin.c.sha256 == d.c.sha256,
        twin.c.id != d.c.id,
        twin.c.voided_at.is_(None),
        twin.c.kind != "IMPORT_FILE",
    )
    rows = {
        r.id: r
        for r in c.execute(
            select(d, p.c.name.label("partner_name"), has_same_file.label("has_same_file"))
            .outerjoin(p, p.c.id == d.c.counterparty)
            .where(d.c.id.in_(ids))
        )
    }
    return [
        Document(
            id=r.id,
            kind=r.kind,
            received_as=r.received_as,
            file_name=r.file_name,
            media_type=r.media_type,
            byte_size=r.byte_size,
            transaction_date=r.transaction_date,
            amount=r.amount,
            partner_id=r.counterparty,
            partner_name=r.partner_name,
            created_at=r.created_at,
            voided_at=r.voided_at,
            void_reason=r.void_reason,
            can_preview=r.media_type in INLINE_TYPES,
            has_same_file=bool(r.has_same_file),
            links=links[r.id],
        )
        for r in (rows[i] for i in ids if i in rows)
    ]


def search(ctx: Context, query: DocumentQuery, cursor: str | None, limit: int) -> DocumentPage:
    """取込元のファイルを除く証憑を、取引日の順に返す。"""
    c, d = ctx.connection, schema.document
    where: list[ColumnElement[bool]] = [
        # 取込元のファイルと、保存した帳簿は、それぞれの画面で示す
        d.c.kind.not_in(("IMPORT_FILE", "GENERATED")),
        d.c.voided_at.is_not(None) if query.voided else d.c.voided_at.is_(None),
    ]
    if query.date_from:
        where.append(d.c.transaction_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(d.c.transaction_date <= query.date_to.isoformat())
    if query.min_amount is not None:
        where.append(d.c.amount >= query.min_amount)
    if query.max_amount is not None:
        where.append(d.c.amount <= query.max_amount)
    if query.partner_id:
        where.append(d.c.counterparty == query.partner_id)
    if query.linked is not None:
        where.append(has_link() if query.linked else ~has_link())
    total = c.execute(select(func.count()).select_from(d).where(*where)).scalar_one()
    order = (func.coalesce(d.c.transaction_date, ""), d.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = c.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return DocumentPage(
        items=load(ctx, [r[1] for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def _editable(ctx: Context, document_id: str) -> Row[Any]:
    found = row(ctx, document_id)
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
    current = {n: before._mapping[n] for n in ("transaction_date", "amount", "counterparty")}
    values = {**current, **sent}
    _check(ctx, before.kind, values)
    d = schema.document
    ctx.connection.execute(d.update().where(d.c.id == document_id).values(**values))
    ctx.audit("document", document_id, "UPDATE", current, values)
    return get(ctx, document_id)


def void(ctx: Context, document_id: str, data: VoidInput) -> Document:
    _editable(ctx, document_id)
    if get(ctx, document_id).links:
        raise conflict("document_linked", "仕訳に結び付いています。先に結び付けを外してください")
    d = schema.document
    ctx.connection.execute(
        d.update().where(d.c.id == document_id).values(voided_at=now_utc(), void_reason=data.reason)
    )
    ctx.audit("document", document_id, "VOID", None, {"void_reason": data.reason})
    return get(ctx, document_id)


class LinkInput(Input):
    journal_entry_id: str


def link(ctx: Context, document_id: str, data: LinkInput) -> Document:
    _editable(ctx, document_id)
    entry = journal.get_entry(ctx, data.journal_entry_id)
    if entry.kind == "REVERSAL" or entry.reversed_by:
        raise conflict("already_reversed", "打ち消された仕訳には結び付けられません")
    journal.link_documents(ctx, entry.id, [document_id])
    return get(ctx, document_id)


def unlink(ctx: Context, document_id: str, link_id: str) -> Document:
    k = schema.document_link
    changed = ctx.connection.execute(
        k.update()
        .where(k.c.id == link_id, k.c.document_id == document_id, k.c.unlinked_at.is_(None))
        .values(unlinked_at=now_utc(), unlinked_by=ctx.actor)
    )
    if changed.rowcount == 0:
        raise not_found("証憑の結び付け")
    return get(ctx, document_id)
