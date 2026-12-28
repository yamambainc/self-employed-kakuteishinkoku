"""取り込んだ明細。"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from service_platform import paging
from sqlalchemy import ColumnElement, Connection, Row, and_, exists, func, or_, select

from books.domain.names import normalize
from books.domain.statement import LineKey, LineState, StatementLine
from books.store import schema
from books.types.sources import LineOrigin, SourceLine, SourceLinePage, SourceLineQuery

# 承認番号による結び付けを残す主体
AUTO_LINK_ACTOR = "system:approval"


def search(
    connection: Connection, query: SourceLineQuery, cursor: str | None, limit: int
) -> SourceLinePage:
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    linked = exists().where(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None))
    where: list[ColumnElement[bool]] = [i.c.id == x.c.source_id]
    if query.nature:
        where.append(i.c.nature == query.nature)
    if query.source_id:
        where.append(x.c.source_id == query.source_id)
    if query.link == "linked":
        where.append(linked)
    elif query.link == "unlinked":
        where += [~linked, x.c.excluded_at.is_(None), x.c.state != "SUPERSEDED"]
    elif query.link == "excluded":
        where.append(x.c.excluded_at.is_not(None))
    if query.date_from:
        where.append(x.c.line_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(x.c.line_date <= query.date_to.isoformat())
    if query.q:
        where.append(text_match(query.q))
    total = connection.execute(select(func.count()).select_from(x, i).where(*where)).scalar_one()
    order = (x.c.line_date, x.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = connection.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return SourceLinePage(
        items=load(connection, [r.id for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def text_match(q: str) -> ColumnElement[bool]:
    """相手の名前か摘要に、q を含む条件。store の中だけで使う。"""
    x = schema.source_line
    options: list[ColumnElement[bool]] = [
        x.c.counterparty_raw.contains(q, autoescape=True),
        x.c.description.contains(q, autoescape=True),
    ]
    if norm := normalize(q):
        options.append(x.c.counterparty_norm.contains(norm, autoescape=True))
    return or_(*options)


def load_origins(connection: Connection, ids: Sequence[str]) -> dict[str, list[LineOrigin]]:
    """明細ごとの、取込元のファイルと行。取り込んだ順に並べる。"""
    o, f, d = schema.source_line_origin, schema.import_file, schema.document
    origins: dict[str, list[LineOrigin]] = defaultdict(list)
    if not ids:
        return origins
    for r in connection.execute(
        select(o.c.source_line_id, d.c.id, d.c.file_name, o.c.row_no)
        .join(f, f.c.id == o.c.import_file_id)
        .join(d, d.c.id == f.c.document_id)
        .where(o.c.source_line_id.in_(ids))
        .order_by(f.c.imported_at)
    ):
        origins[r.source_line_id].append(
            LineOrigin(document_id=r.id, file_name=r.file_name, row_no=r.row_no)
        )
    return origins


def load(connection: Connection, ids: Sequence[str]) -> list[SourceLine]:
    if not ids:
        return []
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    origins = load_origins(connection, ids)
    rows = {
        r.id: r
        for r in connection.execute(
            select(x, i.c.name.label("source_name"), i.c.nature, k.c.transaction_id, k.c.linked_by)
            .join(i, i.c.id == x.c.source_id)
            .outerjoin(k, and_(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None)))
            .where(x.c.id.in_(ids))
        )
    }
    return [
        SourceLine(
            id=r.id,
            source_id=r.source_id,
            source_name=r.source_name,
            nature=r.nature,
            line_date=r.line_date,
            direction=r.direction,
            amount=r.amount,
            balance_amount=r.balance_amount,
            kind_code=r.kind_code,
            counterparty=r.counterparty_raw,
            description=r.description,
            approval_no=r.approval_no,
            original_amount=r.original_amount,
            original_currency=r.original_currency,
            is_pending=r.state == LineState.PENDING,
            transaction_id=r.transaction_id,
            is_auto_linked=r.linked_by == AUTO_LINK_ACTOR,
            excluded_reason=r.excluded_reason,
            origins=origins[r.id],
        )
        for r in (rows[n] for n in ids if n in rows)
    ]


# 取込


@dataclass(frozen=True)
class KnownLine:
    """取り込み済みの明細。"""

    id: str
    line_date: date
    direction: str
    amount: int
    identity_key: str
    occurrence_no: int
    state: str
    superseded_by_id: str | None
    # 後のファイルで補える列
    texts: Mapping[str, Any]


# 後のファイルで補える列
TEXTS = (
    "counterparty_raw",
    "counterparty_norm",
    "description",
    "approval_no",
    "terminal_id",
    "original_amount",
    "original_currency",
)


def _known(row: Row[Any]) -> KnownLine:
    return KnownLine(
        id=row.id,
        line_date=date.fromisoformat(row.line_date),
        direction=row.direction,
        amount=row.amount,
        identity_key=row.identity_key,
        occurrence_no=row.occurrence_no,
        state=row.state,
        superseded_by_id=row.superseded_by_id,
        texts={n: row._mapping[n] for n in TEXTS},
    )


def known(connection: Connection, source_id: str) -> list[KnownLine]:
    """取込元の、すべての明細。"""
    x = schema.source_line
    return [_known(r) for r in connection.execute(select(x).where(x.c.source_id == source_id))]


def find_known(connection: Connection, line_id: str) -> KnownLine:
    x = schema.source_line
    return _known(connection.execute(select(x).where(x.c.id == line_id)).one())


def identity_keys(connection: Connection, source_id: str, start: date, end: date) -> list[str]:
    """期間の中の明細の、照合に使う値。同じ値の明細が複数あれば、その数だけ返す。"""
    x = schema.source_line
    return list(
        connection.execute(
            select(x.c.identity_key).where(
                x.c.source_id == source_id,
                x.c.line_date >= start.isoformat(),
                x.c.line_date <= end.isoformat(),
            )
        ).scalars()
    )


@dataclass(frozen=True)
class NewLine:
    """これから登録する明細。"""

    id: str
    line: StatementLine
    key: LineKey
    # 後のファイルで補える列
    texts: Mapping[str, Any]


def insert(connection: Connection, source_id: str, lines: Sequence[NewLine]) -> None:
    connection.execute(
        schema.source_line.insert(),
        [
            {
                "id": x.id,
                "source_id": source_id,
                "line_date": x.line.line_date.isoformat(),
                "direction": x.line.direction,
                "amount": x.line.amount,
                "balance_amount": x.line.balance_amount,
                "identity_key": x.key.identity_key,
                "occurrence_no": x.key.occurrence_no,
                "kind_code": x.line.kind_code,
                "state": x.line.state,
                **x.texts,
            }
            for x in lines
        ],
    )


def update(connection: Connection, line_id: str, values: Mapping[str, Any]) -> None:
    x = schema.source_line
    connection.execute(x.update().where(x.c.id == line_id).values(**values))


def counterparts(
    connection: Connection,
    source_id: str,
    line_id: str,
    line: StatementLine,
    name: str | None,
    *,
    earlier_days: int,
    settlement_days: int,
) -> list[str]:
    """line が確定の前なら確定後の、確定後なら確定の前の、同じ利用と思われる明細の ID。

    正規化した店名、承認番号、向きが同じものとする。確定した日は、確定の前の日の earlier_days 日前から
    settlement_days 日後までとする。ほかの明細を置き換えた明細を除く。
    """
    x = schema.source_line
    newer = x.alias()
    is_pending = line.state == LineState.PENDING
    replaced = select(newer.c.superseded_by_id).where(newer.c.superseded_by_id.is_not(None))
    # 確定した日から、確定の前の日を引いた日数
    days = func.julianday(x.c.line_date) - func.julianday(line.line_date.isoformat())
    passed = days if is_pending else -days
    found = connection.execute(
        select(x.c.id).where(
            x.c.source_id == source_id,
            x.c.id != line_id,
            x.c.counterparty_norm.is_not_distinct_from(name),
            x.c.approval_no == line.approval_no,
            x.c.direction == line.direction,
            x.c.state == (LineState.CONFIRMED if is_pending else LineState.PENDING),
            x.c.id.not_in(replaced),
            passed.between(-earlier_days, settlement_days),
        )
    ).scalars()
    return list(found)


# 状態


def exclude(connection: Connection, line_id: str, *, excluded_at: str, reason: str) -> None:
    """仕訳の対象から外す。"""
    x = schema.source_line
    connection.execute(
        x.update().where(x.c.id == line_id).values(excluded_at=excluded_at, excluded_reason=reason)
    )


def include(connection: Connection, line_id: str) -> None:
    """対象に戻す。"""
    x = schema.source_line
    connection.execute(
        x.update().where(x.c.id == line_id).values(excluded_at=None, excluded_reason=None)
    )
