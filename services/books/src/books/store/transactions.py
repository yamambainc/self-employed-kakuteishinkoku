"""取引、明細との結び付け、仕訳との対応。"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from service_platform import paging
from sqlalchemy import ColumnElement, Connection, and_, exists, func, or_, select

from books.domain.statement import Direction, Nature
from books.store import schema, source_lines
from books.types.journal import EntryRef
from books.types.transactions import (
    LedgerLine,
    RelatedTransaction,
    StatusCounts,
    Transaction,
    TransactionPage,
    TransactionQuery,
)

# 参照


def _posted(transaction_id: ColumnElement[Any]) -> ColumnElement[bool]:
    g = schema.transaction_posting
    return exists().where(g.c.transaction_id == transaction_id, g.c.released_at.is_(None))


def search(
    connection: Connection, query: TransactionQuery, cursor: str | None, limit: int
) -> TransactionPage:
    t, k = schema.transaction, schema.transaction_link
    x, i = schema.source_line, schema.import_source
    where: list[ColumnElement[bool]] = [
        t.c.merged_into_id.is_(None),
        k.c.transaction_id == t.c.id,
        k.c.unlinked_at.is_(None),
        x.c.id == k.c.source_line_id,
        i.c.id == x.c.source_id,
        i.c.nature == Nature.LEDGER,
    ]
    if query.source_id:
        where.append(x.c.source_id == query.source_id)
    if query.direction:
        where.append(x.c.direction == query.direction)
    if query.date_from:
        where.append(x.c.line_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(x.c.line_date <= query.date_to.isoformat())
    if query.min_amount is not None:
        where.append(x.c.amount >= query.min_amount)
    if query.max_amount is not None:
        where.append(x.c.amount <= query.max_amount)
    if query.q:
        # 結び付いた利用明細の店名でも探せる
        k2, x2 = k.alias(), schema.source_line.alias()
        in_detail = exists().where(
            k2.c.transaction_id == t.c.id,
            k2.c.unlinked_at.is_(None),
            x2.c.id == k2.c.source_line_id,
            or_(
                x2.c.counterparty_raw.contains(query.q, autoescape=True),
                x2.c.description.contains(query.q, autoescape=True),
            ),
        )
        where.append(or_(source_lines.text_match(query.q), in_detail))
    posted = _posted(t.c.id)
    counts = {
        bool(r[0]): r[1]
        for r in connection.execute(
            select(posted, func.count()).select_from(t, k, x, i).where(*where).group_by(posted)
        )
    }
    if query.status:
        where.append(posted if query.status == "posted" else ~posted)
    total = counts.get(query.status == "posted", 0) if query.status else sum(counts.values())
    order = (x.c.line_date, x.c.id, t.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = connection.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return TransactionPage(
        items=load(connection, [r[2] for r in page]),
        total=total,
        counts=StatusCounts(unposted=counts.get(False, 0), posted=counts.get(True, 0)),
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def load(connection: Connection, ids: Sequence[str]) -> list[Transaction]:
    t, k = schema.transaction, schema.transaction_link
    x, i, a = schema.source_line, schema.import_source, schema.account
    root = func.coalesce(t.c.merged_into_id, t.c.id)
    ledger: dict[str, list[tuple[bool, LedgerLine]]] = defaultdict(list)
    detail_ids: dict[str, list[str]] = defaultdict(list)
    rows = connection.execute(
        select(
            root.label("root"),
            t.c.merged_into_id,
            x,
            i.c.name.label("source_name"),
            i.c.nature,
            a.c.code.label("account_code"),
            a.c.name.label("account_name"),
        )
        .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
        .join(x, x.c.id == k.c.source_line_id)
        .join(i, i.c.id == x.c.source_id)
        .outerjoin(a, a.c.code == i.c.ledger_account_code)
        # まとめた取引の明細も、索引で探す
        .where(or_(t.c.id.in_(ids), t.c.merged_into_id.in_(ids)))
        .order_by(x.c.line_date, x.c.id)
    ).all()
    origins = source_lines.load_origins(
        connection, [r.id for r in rows if r.nature != Nature.DETAIL]
    )
    for r in rows:
        if r.nature == Nature.DETAIL:
            detail_ids[r.root].append(r.id)
            continue
        line = LedgerLine(
            id=r.id,
            source_id=r.source_id,
            source_name=r.source_name,
            account_code=r.account_code,
            account_name=r.account_name,
            line_date=r.line_date,
            direction=r.direction,
            amount=r.amount,
            kind_code=r.kind_code,
            counterparty=r.counterparty_raw,
            description=r.description,
            approval_no=r.approval_no,
            origins=origins[r.id],
        )
        ledger[r.root].append((r.merged_into_id is not None, line))
    details = {
        d.id: d
        for d in source_lines.load(connection, [n for ns in detail_ids.values() for n in ns])
    }
    entries = _entries(connection, ids)
    related = _related(connection, ids)
    result = []
    for n in ids:
        # 自分の明細を先に、まとめた取引の明細を後に置く
        lines = [line for _, line in sorted(ledger[n], key=lambda pair: pair[0])]
        if not lines:
            continue
        own = [details[d] for d in detail_ids[n]]
        entry = entries.get(n)
        names = [line.counterparty for line in lines] + [
            d.counterparty or d.description for d in own
        ]
        result.append(
            Transaction(
                id=n,
                line_date=lines[0].line_date,
                direction=lines[0].direction,
                amount=lines[0].amount,
                counterparty=next((name for name in names if name), None),
                description=next((x.description for x in lines if x.description), None),
                status="posted" if entry else "unposted",
                entry=entry[0] if entry else None,
                entry_accounts=entry[1] if entry else [],
                ledger_lines=lines,
                detail_lines=own,
                is_merged=len(lines) > 1,
                is_card_refund=lines[0].direction == Direction.IN
                and lines[0].approval_no is not None,
                related=related.get(n),
            )
        )
    return result


def _related(connection: Connection, ids: Sequence[str]) -> dict[str, RelatedTransaction]:
    t = schema.transaction
    rows = connection.execute(
        select(t.c.id, t.c.related_transaction_id).where(
            t.c.id.in_(ids), t.c.related_transaction_id.is_not(None)
        )
    ).all()
    if not rows:
        return {}
    originals = {x.id: x for x in load(connection, [r.related_transaction_id for r in rows])}
    return {
        r.id: RelatedTransaction(
            id=x.id,
            line_date=x.line_date,
            amount=x.amount,
            counterparty=x.counterparty,
            entry=x.entry,
        )
        for r in rows
        if (x := originals.get(r.related_transaction_id))
    }


def _entries(connection: Connection, ids: Sequence[str]) -> dict[str, tuple[EntryRef, list[str]]]:
    """取引ごとの有効な仕訳と、口座のほかの科目の名前。"""
    g, e = schema.transaction_posting, schema.journal_entry
    x, a, i = schema.journal_line, schema.account, schema.import_source
    ledger_accounts = select(i.c.ledger_account_code).where(i.c.nature == Nature.LEDGER)
    found: dict[str, tuple[EntryRef, list[str]]] = {}
    for r in connection.execute(
        select(
            g.c.transaction_id,
            e.c.id,
            e.c.entry_no,
            a.c.code,
            a.c.name,
            a.c.code.in_(ledger_accounts).label("is_ledger"),
        )
        .join(e, e.c.id == g.c.journal_entry_id)
        .join(x, x.c.entry_id == e.c.id)
        .join(a, a.c.code == x.c.account_code)
        .where(g.c.transaction_id.in_(ids), g.c.released_at.is_(None))
        .order_by(x.c.line_no)
    ):
        _, names = found.setdefault(r.transaction_id, (EntryRef(id=r.id, entry_no=r.entry_no), []))
        if not r.is_ledger and r.name not in names:
            names.append(r.name)
    return found


def root_of(connection: Connection, transaction_id: str) -> str | None:
    """まとめた取引なら、残した方の ID。無ければ None。"""
    t = schema.transaction
    row = connection.execute(select(t).where(t.c.id == transaction_id)).one_or_none()
    return str(row.merged_into_id or row.id) if row else None


def unposted_of(connection: Connection, line_ids: Sequence[str]) -> list[str]:
    """口座の明細の、まだ仕訳していない取引。まとめて残さなかった取引を除く。"""
    t, k, x = schema.transaction, schema.transaction_link, schema.source_line
    i = schema.import_source
    return list(
        connection.execute(
            select(t.c.id)
            .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
            .join(x, x.c.id == k.c.source_line_id)
            .join(i, and_(i.c.id == x.c.source_id, i.c.nature == Nature.LEDGER))
            .where(x.c.id.in_(line_ids), t.c.merged_into_id.is_(None), ~_posted(t.c.id))
            .order_by(x.c.line_date, x.c.id)
        ).scalars()
    )


def possible_entry_ids(
    connection: Connection, transactions: Sequence[Transaction], near_days: int
) -> dict[str, list[str]]:
    """取引の ID ごとの、同じ動きを表す可能性がある仕訳。日付と番号の順。無ければ、ID も入れない。

    同じ科目の額が一致し、日付が近い仕訳のうち、この口座の明細にまだ対応していないもの。
    もう一方の口座の取引から作った、口座間の移動の仕訳も含む。
    期首残高の仕訳、決算の仕訳、反対仕訳と、打ち消した仕訳を除く。
    """
    lines = [line for x in transactions for line in x.ledger_lines]
    if not lines:
        return {}
    near = timedelta(days=near_days)
    e, x = schema.journal_entry, schema.journal_line
    other = e.alias()
    signed = func.sum(func.iif(x.c.side == "DEBIT", x.c.amount, -x.c.amount))
    entries: dict[tuple[str, int], list[tuple[date, str]]] = defaultdict(list)
    for entry_id, account, day, amount in connection.execute(
        select(e.c.id, x.c.account_code, e.c.entry_date, signed)
        .join(x, x.c.entry_id == e.c.id)
        .where(
            e.c.state == "POSTED",
            e.c.kind == "NORMAL",
            e.c.entry_date >= (min(n.line_date for n in lines) - near).isoformat(),
            e.c.entry_date <= (max(n.line_date for n in lines) + near).isoformat(),
            x.c.account_code.in_({n.account_code for n in lines}),
            ~exists().where(other.c.reverses_entry_id == e.c.id),
        )
        .group_by(e.c.id, x.c.account_code)
        .order_by(e.c.entry_date, e.c.entry_no)
    ):
        entries[account, amount].append((date.fromisoformat(day), entry_id))
    matches = [
        (n.id, line.source_id, entry_id)
        for n in transactions
        for line in n.ledger_lines
        for day, entry_id in entries.get(
            (line.account_code, line.amount if line.direction == Direction.IN else -line.amount), ()
        )
        if abs(day - line.line_date) <= near
    ]
    known = _sources_of_entries(connection, {entry_id for _, _, entry_id in matches})
    found: dict[str, list[str]] = {}
    for transaction_id, source_id, entry_id in matches:
        if source_id not in known[entry_id]:
            ids = found.setdefault(transaction_id, [])
            if entry_id not in ids:
                ids.append(entry_id)
    return found


def _sources_of_entries(connection: Connection, entry_ids: Collection[str]) -> dict[str, set[str]]:
    """仕訳ごとの、対応する取引の明細の取込元。まとめた取引の明細も数える。"""
    g, t = schema.transaction_posting, schema.transaction
    k, s = schema.transaction_link, schema.source_line
    found: dict[str, set[str]] = defaultdict(set)
    if not entry_ids:
        return found
    for entry_id, source_id in connection.execute(
        select(g.c.journal_entry_id, s.c.source_id)
        .join(t, or_(t.c.id == g.c.transaction_id, t.c.merged_into_id == g.c.transaction_id))
        .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
        .join(s, s.c.id == k.c.source_line_id)
        .where(g.c.journal_entry_id.in_(entry_ids), g.c.released_at.is_(None))
    ):
        found[entry_id].add(source_id)
    return found


def possible_transfer_ids(
    connection: Connection, lines: Sequence[LedgerLine], near_days: int
) -> dict[str, list[str]]:
    """明細の ID ごとの、別の口座の、逆向きで同じ額の、同じ年で日付が近い取引。日付の順。

    まとめた取引を除く。無ければ、ID も入れない。
    """
    if not lines:
        return {}
    near = timedelta(days=near_days)
    t, k = schema.transaction, schema.transaction_link
    x, i = schema.source_line, schema.import_source
    child = t.alias()
    others: dict[tuple[str, int], list[tuple[str, str, date]]] = defaultdict(list)
    for transaction_id, source_id, direction, amount, line_date in connection.execute(
        select(t.c.id, x.c.source_id, x.c.direction, x.c.amount, x.c.line_date)
        .join(k, k.c.transaction_id == t.c.id)
        .join(x, x.c.id == k.c.source_line_id)
        .join(i, i.c.id == x.c.source_id)
        .where(
            t.c.merged_into_id.is_(None),
            ~exists().where(child.c.merged_into_id == t.c.id),
            k.c.unlinked_at.is_(None),
            i.c.nature == Nature.LEDGER,
            x.c.line_date >= (min(n.line_date for n in lines) - near).isoformat(),
            x.c.line_date <= (max(n.line_date for n in lines) + near).isoformat(),
            x.c.amount.in_({n.amount for n in lines}),
        )
        .order_by(x.c.line_date)
    ):
        others[direction, amount].append((transaction_id, source_id, date.fromisoformat(line_date)))
    found: dict[str, list[str]] = {}
    for n in lines:
        side = Direction.OUT if n.direction == Direction.IN else Direction.IN
        for transaction_id, source_id, day in others.get((side, n.amount), ()):
            if (
                source_id != n.source_id
                and day.year == n.line_date.year
                and abs(day - n.line_date) <= near
            ):
                found.setdefault(n.id, []).append(transaction_id)
    return found


# 仕訳との対応


@dataclass(frozen=True)
class Posting:
    """有効な、取引と仕訳の対応。"""

    id: str
    transaction_id: str
    entry_id: str
    # 取引から作った仕訳か。手で登録した仕訳に対応させたときは偽
    is_entry_created: bool


def posting_of(connection: Connection, transaction_id: str) -> Posting | None:
    g = schema.transaction_posting
    return _posting(connection, g.c.transaction_id == transaction_id)


def posting_of_entry(connection: Connection, entry_id: str) -> Posting | None:
    g = schema.transaction_posting
    return _posting(connection, g.c.journal_entry_id == entry_id)


def _posting(connection: Connection, condition: ColumnElement[bool]) -> Posting | None:
    g = schema.transaction_posting
    row = connection.execute(select(g).where(condition, g.c.released_at.is_(None))).one_or_none()
    if row is None:
        return None
    return Posting(row.id, row.transaction_id, row.journal_entry_id, bool(row.is_entry_created))


def insert_posting(
    connection: Connection,
    posting_id: str,
    transaction_id: str,
    entry_id: str,
    *,
    is_entry_created: bool,
) -> None:
    connection.execute(
        schema.transaction_posting.insert().values(
            id=posting_id,
            transaction_id=transaction_id,
            journal_entry_id=entry_id,
            is_entry_created=int(is_entry_created),
        )
    )


def release_posting(connection: Connection, posting_id: str, released_at: str) -> None:
    g = schema.transaction_posting
    connection.execute(g.update().where(g.c.id == posting_id).values(released_at=released_at))


def last_entry_id(
    connection: Connection,
    direction: str,
    *,
    names: Collection[str] = (),
    description: str | None = None,
) -> str | None:
    """同じ向きの取引に対応する、最後に確定した仕訳。

    names があれば、正規化した相手の名前がどれかと同じ明細を見る。
    無ければ、相手の名前が無く、摘要が description と全く同じ明細を見る。
    """
    g, e = schema.transaction_posting, schema.journal_entry
    k, x = schema.transaction_link, schema.source_line
    is_same = (
        x.c.counterparty_norm.in_(list(names))
        if names
        else x.c.counterparty_norm.is_(None) & (x.c.description == description)
    )
    return connection.execute(
        select(e.c.id)
        .join(g, (g.c.journal_entry_id == e.c.id) & g.c.released_at.is_(None))
        .join(k, (k.c.transaction_id == g.c.transaction_id) & k.c.unlinked_at.is_(None))
        .join(x, x.c.id == k.c.source_line_id)
        .where(is_same, x.c.direction == direction)
        .order_by(e.c.posted_at.desc(), e.c.id.desc())
        .limit(1)
    ).scalar()


# 返金の元の支払い


def possible_originals(
    connection: Connection, refund: LedgerLine, name: str | None, *, within_days: int, limit: int
) -> list[tuple[str, bool]]:
    """返金の元になりうる支払いの、取引の ID と、承認番号が同じか。

    同じ口座の、返金の日までの within_days 日の、返金の額以上の出金を見る。承認番号が同じか、
    正規化した名前と額が同じものとする。承認番号が同じものを先に、額と日付の近い順に並べる。
    """
    t, k, x = schema.transaction, schema.transaction_link, schema.source_line
    day = refund.line_date.isoformat()
    is_same_approval = x.c.approval_no == refund.approval_no
    rows = connection.execute(
        select(func.coalesce(t.c.merged_into_id, t.c.id), is_same_approval)
        .join(k, k.c.transaction_id == t.c.id)
        .join(x, x.c.id == k.c.source_line_id)
        .where(
            k.c.unlinked_at.is_(None),
            x.c.source_id == refund.source_id,
            x.c.direction == Direction.OUT,
            x.c.amount >= refund.amount,
            x.c.line_date <= day,
            func.julianday(day) - func.julianday(x.c.line_date) <= within_days,
            is_same_approval | ((x.c.counterparty_norm == name) & (x.c.amount == refund.amount)),
        )
        .order_by(
            is_same_approval.desc(), x.c.amount != refund.amount, x.c.line_date.desc(), x.c.id
        )
        .limit(limit)
    ).all()
    return [(r[0], bool(r[1])) for r in rows]


def count_refunds(
    connection: Connection, original_ids: Collection[str], except_id: str
) -> dict[str, int]:
    """元の支払いごとの、結び付けてある返金の件数。except_id と、まとめた取引を除く。"""
    t = schema.transaction
    return {
        r[0]: r[1]
        for r in connection.execute(
            select(t.c.related_transaction_id, func.count())
            .where(
                t.c.related_transaction_id.in_(list(original_ids)),
                t.c.id != except_id,
                t.c.merged_into_id.is_(None),
            )
            .group_by(t.c.related_transaction_id)
        )
    }


# 登録と変更


def insert(connection: Connection, transaction_ids: Sequence[str]) -> None:
    connection.execute(schema.transaction.insert(), [{"id": n} for n in transaction_ids])


def set_related(connection: Connection, transaction_id: str, original_id: str) -> None:
    t = schema.transaction
    connection.execute(
        t.update().where(t.c.id == transaction_id).values(related_transaction_id=original_id)
    )


def merge(connection: Connection, transaction_id: str, kept_id: str) -> None:
    t = schema.transaction
    connection.execute(t.update().where(t.c.id == transaction_id).values(merged_into_id=kept_id))


def unmerge(connection: Connection, kept_id: str) -> None:
    t = schema.transaction
    connection.execute(t.update().where(t.c.merged_into_id == kept_id).values(merged_into_id=None))


# 明細との結び付け


@dataclass(frozen=True)
class Link:
    """有効な、明細と取引の結び付け。"""

    transaction_id: str
    linked_by: str


def link_of(connection: Connection, line_id: str) -> Link | None:
    k = schema.transaction_link
    row = connection.execute(
        select(k).where(k.c.source_line_id == line_id, k.c.unlinked_at.is_(None))
    ).one_or_none()
    return Link(row.transaction_id, row.linked_by) if row else None


def insert_links(
    connection: Connection,
    links: Sequence[tuple[str, str, str]],
    *,
    linked_at: str,
    linked_by: str,
) -> None:
    """links は、結び付けの ID、取引の ID、明細の ID の組。"""
    connection.execute(
        schema.transaction_link.insert(),
        [
            {
                "id": link_id,
                "transaction_id": transaction_id,
                "source_line_id": line_id,
                "linked_at": linked_at,
                "linked_by": linked_by,
            }
            for link_id, transaction_id, line_id in links
        ],
    )


def unlink(connection: Connection, line_id: str, *, unlinked_at: str, unlinked_by: str) -> None:
    k = schema.transaction_link
    connection.execute(
        k.update()
        .where(k.c.source_line_id == line_id, k.c.unlinked_at.is_(None))
        .values(unlinked_at=unlinked_at, unlinked_by=unlinked_by)
    )


def is_linked_to_past_transaction(connection: Connection, line_id: str, past_line_id: str) -> bool:
    """line_id の今の取引が、past_line_id に結び付いたことのある取引か。"""
    k = schema.transaction_link
    before = select(k.c.transaction_id).where(k.c.source_line_id == past_line_id)
    found = select(k.c.id).where(
        k.c.source_line_id == line_id,
        k.c.unlinked_at.is_(None),
        k.c.transaction_id.in_(before),
    )
    return connection.execute(found).first() is not None


@dataclass(frozen=True)
class ApprovalMatch:
    """承認番号などが同じ、利用明細と支払い。"""

    line_id: str
    transaction_id: str
    # 利用者が、この組の結び付けを取り消したことがある
    is_refused: bool


def approval_matches(
    connection: Connection, source_id: str, within_days: int
) -> list[ApprovalMatch]:
    """source_id の口座の支払いと、その利用明細の、承認番号、金額、向きが同じで、
    日付が within_days 日以内の組。

    まだ結び付いていない利用明細だけを見る。対象から外した明細と、確定後の明細に置き換えた明細、
    同じカードの別の利用明細が付いている支払いを除く。
    """
    x, i = schema.source_line, schema.import_source
    k, t = schema.transaction_link, schema.transaction
    detail, bank = x.alias("detail"), x.alias("bank")
    own, tried, other, other_line = k.alias(), k.alias(), k.alias(), x.alias()
    linked = exists().where(own.c.source_line_id == detail.c.id, own.c.unlinked_at.is_(None))
    refused = exists().where(
        tried.c.source_line_id == detail.c.id, tried.c.transaction_id == t.c.id
    )
    # 同じカードの別の利用明細が、もう付いている支払い
    taken = exists().where(
        other.c.transaction_id == t.c.id,
        other.c.unlinked_at.is_(None),
        other_line.c.id == other.c.source_line_id,
        other_line.c.source_id == detail.c.source_id,
    )
    rows = connection.execute(
        select(detail.c.id, t.c.id, refused.label("refused"))
        .join(i, i.c.id == detail.c.source_id)
        .join(
            bank,
            and_(
                bank.c.source_id == i.c.parent_source_id,
                bank.c.approval_no == detail.c.approval_no,
                bank.c.amount == detail.c.amount,
                bank.c.direction == detail.c.direction,
                func.abs(func.julianday(bank.c.line_date) - func.julianday(detail.c.line_date))
                <= within_days,
            ),
        )
        .join(k, and_(k.c.source_line_id == bank.c.id, k.c.unlinked_at.is_(None)))
        .join(t, t.c.id == k.c.transaction_id)
        .where(
            i.c.parent_source_id == source_id,
            detail.c.state != "SUPERSEDED",
            detail.c.excluded_at.is_(None),
            ~linked,
            ~taken,
        )
        .order_by(detail.c.line_date, detail.c.id)
    ).all()
    return [ApprovalMatch(r[0], r[1], bool(r[2])) for r in rows]
