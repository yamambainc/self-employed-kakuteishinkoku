"""証憑のファイルと、申告情報や繰越損失との結び付け。"""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from service_platform import documents as stored
from service_platform.documents import StoredFile
from service_platform.files import INLINE_TYPES, Received
from sqlalchemy import ColumnElement, Connection, Row, select

from filing.store import schema
from filing.types.documents import Document, DocumentLink, DocumentRef, LinkInput


def registered(connection: Connection) -> list[Document]:
    """登録した順。無効にしたものと、保存した書類を除く。"""
    d = schema.document
    rows = connection.execute(
        select(d).where(d.c.voided_at.is_(None), d.c.kind != "GENERATED").order_by(d.c.id)
    ).all()
    return _load(connection, rows)


def find(connection: Connection, document_id: str) -> Document | None:
    """無効にしたものと、保存した書類も返す。"""
    row = _row(connection, document_id)
    return _load(connection, [row])[0] if row else None


def find_file(connection: Connection, document_id: str) -> StoredFile | None:
    """無効にしたものと、保存した書類も返す。"""
    row = _row(connection, document_id)
    return file_of(row) if row else None


def _row(connection: Connection, document_id: str) -> Row[Any] | None:
    d = schema.document
    return connection.execute(select(d).where(d.c.id == document_id)).one_or_none()


def file_of(row: Row[Any]) -> StoredFile:
    """document の行が指すファイル。store の中だけで使う。"""
    return StoredFile(row.object_key, row.file_name, row.media_type, row.byte_size)


def _load(connection: Connection, rows: Sequence[Row[Any]]) -> list[Document]:
    k = schema.document_link
    lost = _lost(connection, [r.id for r in rows])
    links: dict[str, list[DocumentLink]] = defaultdict(list)
    for r in connection.execute(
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
            **_ref(r, lost).model_dump(),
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


def _lost(connection: Connection, ids: Collection[str]) -> dict[str, str]:
    """元のファイルも無いことを確かめた日時。証憑の ID ごと。"""
    x = schema.platform.document_file_loss
    rows = connection.execute(
        select(x.c.document_id, x.c.confirmed_at).where(
            x.c.document_id.in_(ids), x.c.found_at.is_(None)
        )
    )
    return {r.document_id: r.confirmed_at for r in rows}


def _ref(r: Row[Any], lost: Mapping[str, str]) -> DocumentRef:
    return DocumentRef(
        id=r.id,
        file_name=r.file_name,
        can_preview=r.media_type in INLINE_TYPES,
        file_lost_at=lost.get(r.id),
    )


def linked(connection: Connection, targets: Collection[str]) -> dict[str, list[DocumentRef]]:
    """申告情報か繰越損失の ID ごとの、結び付いた証憑。"""
    d, k = schema.document, schema.document_link
    found: dict[str, list[DocumentRef]] = defaultdict(list)
    rows = connection.execute(
        select(d, k.c.filing_input_id, k.c.loss_carryover_id)
        .join(k, k.c.document_id == d.c.id)
        .where(
            k.c.unlinked_at.is_(None),
            k.c.filing_input_id.in_(targets) | k.c.loss_carryover_id.in_(targets),
        )
        .order_by(k.c.id)
    ).all()
    lost = _lost(connection, [r.id for r in rows])
    for r in rows:
        found[r.filing_input_id or r.loss_carryover_id].append(_ref(r, lost))
    return found


def insert_file(connection: Connection, received: Received, actor: str, **values: Any) -> str:
    """保管したファイルを指す行を作り、ID を返す。"""
    return stored.insert(connection, schema.document, received, actor, **values)


def void(connection: Connection, document_id: str, *, voided_at: str, reason: str) -> None:
    d = schema.document
    connection.execute(
        d.update().where(d.c.id == document_id).values(voided_at=voided_at, void_reason=reason)
    )


# 結び付け


@dataclass(frozen=True)
class ActiveLink:
    """外していない結び付け。year は、結び付けた申告情報の年分。繰越損失では None。"""

    id: str
    year: int | None


def find_link(connection: Connection, document_id: str, link_id: str) -> ActiveLink | None:
    k, i = schema.document_link, schema.filing_input
    row = connection.execute(
        select(k.c.id, i.c.year)
        .outerjoin(i, i.c.id == k.c.filing_input_id)
        .where(k.c.id == link_id, k.c.document_id == document_id, k.c.unlinked_at.is_(None))
    ).one_or_none()
    return ActiveLink(row.id, row.year) if row else None


def insert_link(
    connection: Connection,
    link_id: str,
    document_id: str,
    target: LinkInput,
    *,
    linked_at: str,
    linked_by: str,
) -> None:
    connection.execute(
        schema.document_link.insert().values(
            id=link_id,
            document_id=document_id,
            linked_at=linked_at,
            linked_by=linked_by,
            filing_input_id=target.filing_input_id,
            loss_carryover_id=target.loss_carryover_id,
        )
    )


def unlink(connection: Connection, link_id: str, *, unlinked_at: str, unlinked_by: str) -> None:
    _unlink(connection, schema.document_link.c.id == link_id, unlinked_at, unlinked_by)


def unlink_target(
    connection: Connection, target_id: str, *, unlinked_at: str, unlinked_by: str
) -> None:
    """申告情報か繰越損失から、すべての証憑を外す。"""
    k = schema.document_link
    where = (k.c.filing_input_id == target_id) | (k.c.loss_carryover_id == target_id)
    _unlink(connection, where, unlinked_at, unlinked_by)


def _unlink(
    connection: Connection, where: ColumnElement[bool], unlinked_at: str, unlinked_by: str
) -> None:
    k = schema.document_link
    connection.execute(
        k.update()
        .where(where, k.c.unlinked_at.is_(None))
        .values(unlinked_at=unlinked_at, unlinked_by=unlinked_by)
    )
