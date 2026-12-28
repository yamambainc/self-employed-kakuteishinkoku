"""証憑のファイルと、仕訳との結び付け。"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from service_platform import documents as stored
from service_platform import paging
from service_platform.documents import StoredFile
from service_platform.files import INLINE_TYPES, Received
from sqlalchemy import ColumnElement, Connection, Row, exists, func, select

from books.store import schema
from books.types.documents import Document, DocumentLink, DocumentPage, DocumentQuery
from books.types.journal import EntryRef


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


@dataclass(frozen=True)
class DocumentMatch:
    """取引と合いそうな証憑。"""

    id: str
    file_name: str
    partner_id: str | None
    partner_name: str | None


def unlinked_near(
    connection: Connection, *, kinds: Collection[str], amount: int, day: date, within_days: int
) -> list[DocumentMatch]:
    """金額が同じで、日付が day の前後 within_days 日の、仕訳に結び付いていない証憑。

    無効にした証憑を除く。
    """
    d, p = schema.document, schema.partner
    rows = connection.execute(
        select(d, p.c.name.label("partner_name"))
        .outerjoin(p, p.c.id == d.c.counterparty)
        .where(
            d.c.kind.in_(list(kinds)),
            d.c.voided_at.is_(None),
            d.c.amount == amount,
            func.abs(func.julianday(d.c.transaction_date) - func.julianday(day.isoformat()))
            <= within_days,
            ~has_link(),
        )
        .order_by(d.c.transaction_date, d.c.id)
    )
    return [DocumentMatch(r.id, r.file_name, r.counterparty, r.partner_name) for r in rows]


# 参照


@dataclass(frozen=True)
class StoredDocument:
    """登録した内容と、保管したファイル。"""

    kind: str
    voided_at: str | None
    transaction_date: str | None
    amount: int | None
    partner_id: str | None
    file: StoredFile


def find(connection: Connection, document_id: str) -> StoredDocument | None:
    """取込元のファイルと、保存した帳簿も返す。"""
    d = schema.document
    row = connection.execute(select(d).where(d.c.id == document_id)).one_or_none()
    if row is None:
        return None
    return StoredDocument(
        kind=row.kind,
        voided_at=row.voided_at,
        transaction_date=row.transaction_date,
        amount=row.amount,
        partner_id=row.counterparty,
        file=file_of(row),
    )


def file_of(row: Row[Any]) -> StoredFile:
    """document の行が指すファイル。store の中だけで使う。"""
    return StoredFile(row.object_key, row.file_name, row.media_type, row.byte_size)


def is_imported(connection: Connection, sha256: str) -> bool:
    """同じ内容のファイルを、明細として取り込んだか。"""
    d = schema.document
    found = select(d.c.id).where(d.c.sha256 == sha256, d.c.kind == "IMPORT_FILE")
    return connection.execute(found).first() is not None


def load(connection: Connection, ids: Sequence[str]) -> list[Document]:
    """ids の順。打ち消した仕訳への結び付けを除く。"""
    d, k, e, p = schema.document, schema.document_link, schema.journal_entry, schema.partner
    x = schema.platform.document_file_loss
    reversal = e.alias()
    links: dict[str, list[DocumentLink]] = defaultdict(list)
    for r in connection.execute(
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
                entry=EntryRef(id=r.id, entry_no=r.entry_no),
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
        for r in connection.execute(
            select(
                d,
                p.c.name.label("partner_name"),
                has_same_file.label("has_same_file"),
                x.c.confirmed_at.label("file_lost_at"),
            )
            .outerjoin(p, p.c.id == d.c.counterparty)
            .outerjoin(x, (x.c.document_id == d.c.id) & x.c.found_at.is_(None))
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
            file_lost_at=r.file_lost_at,
            can_preview=r.media_type in INLINE_TYPES,
            has_same_file=bool(r.has_same_file),
            links=links[r.id],
        )
        for r in (rows[i] for i in ids if i in rows)
    ]


def search(
    connection: Connection, query: DocumentQuery, cursor: str | None, limit: int
) -> DocumentPage:
    """取込元のファイルを除く証憑を、取引日の順に返す。"""
    d = schema.document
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
    total = connection.execute(select(func.count()).select_from(d).where(*where)).scalar_one()
    order = (func.coalesce(d.c.transaction_date, ""), d.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = connection.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return DocumentPage(
        items=load(connection, [r[1] for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


# 登録と変更


def insert_file(connection: Connection, received: Received, actor: str, **values: Any) -> str:
    """保管したファイルを指す行を作り、ID を返す。"""
    return stored.insert(connection, schema.document, received, actor, **values)


def update(
    connection: Connection,
    document_id: str,
    *,
    transaction_date: str | None,
    amount: int | None,
    partner_id: str | None,
) -> None:
    d = schema.document
    connection.execute(
        d.update()
        .where(d.c.id == document_id)
        .values(transaction_date=transaction_date, amount=amount, counterparty=partner_id)
    )


def void(connection: Connection, document_id: str, *, voided_at: str, reason: str) -> None:
    d = schema.document
    connection.execute(
        d.update().where(d.c.id == document_id).values(voided_at=voided_at, void_reason=reason)
    )


def unlink(
    connection: Connection, document_id: str, link_id: str, *, unlinked_at: str, unlinked_by: str
) -> bool:
    """有効な結び付けがあれば外し、外したかを返す。"""
    k = schema.document_link
    changed = connection.execute(
        k.update()
        .where(k.c.id == link_id, k.c.document_id == document_id, k.c.unlinked_at.is_(None))
        .values(unlinked_at=unlinked_at, unlinked_by=unlinked_by)
    )
    return changed.rowcount > 0
