"""取引の検索、仕訳、明細の結び付け、口座間の移動のまとめ。"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any, Literal, Self

from pydantic import Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, errors_under, not_found, unprocessable
from sqlalchemy import ColumnElement, Row, and_, exists, func, or_, select

from books.domain.statement import Direction, KindCode
from books.store import schema
from books.types.journal import (
    CorrectionInput,
    CorrectionResult,
    EntryContent,
    EntryRef,
    JournalEntry,
    ReversalInput,
)
from books.usecase import asset_candidates, journal, liabilities, sources
from books.usecase.context import Context

NEAR_DAYS = 7
# 利用明細と銀行の明細の日付は、処理の都合で前後にずれる
AUTO_LINK_DAYS = 3


class LedgerLine(Output):
    """口座やカードの明細。取引の日付と金額の根拠になる。"""

    id: str
    source_id: str
    source_name: str
    account_code: str
    account_name: str
    line_date: date
    direction: Direction
    amount: int
    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None
    origins: list[sources.LineOrigin]


class RelatedTransaction(Output):
    """返金の、元の支払い。"""

    id: str
    line_date: date
    amount: int
    counterparty: str | None
    entry: EntryRef | None


class Transaction(Output):
    id: str
    line_date: date
    direction: Direction
    amount: int
    # 相手の名前。明細に無ければ、結び付いた利用明細の店名
    counterparty: str | None
    description: str | None
    status: Literal["unposted", "posted"]
    entry: EntryRef | None
    entry_accounts: list[str]
    ledger_lines: list[LedgerLine]
    detail_lines: list[sources.SourceLine]
    is_merged: bool
    # カードの支払いの取消や返金か
    is_card_refund: bool
    related: RelatedTransaction | None


class StatusCounts(Output):
    unposted: int
    posted: int


class TransactionPage(paging.Page):
    items: list[Transaction]
    counts: StatusCounts


class TransactionQuery(Input):
    status: Literal["unposted", "posted"] | None = None
    source_id: str | None = None
    direction: Direction | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    q: str | None = None


def _posted(transaction_id: ColumnElement[Any]) -> ColumnElement[bool]:
    g = schema.transaction_posting
    return exists().where(g.c.transaction_id == transaction_id, g.c.released_at.is_(None))


def search(
    ctx: Context, query: TransactionQuery, cursor: str | None, limit: int
) -> TransactionPage:
    c = ctx.connection
    t, k = schema.transaction, schema.transaction_link
    x, i = schema.source_line, schema.import_source
    where: list[ColumnElement[bool]] = [
        t.c.merged_into_id.is_(None),
        k.c.transaction_id == t.c.id,
        k.c.unlinked_at.is_(None),
        x.c.id == k.c.source_line_id,
        i.c.id == x.c.source_id,
        i.c.nature == "LEDGER",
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
        where.append(or_(sources.text_match(query.q), in_detail))
    posted = _posted(t.c.id)
    counts = {
        bool(r[0]): r[1]
        for r in c.execute(
            select(posted, func.count()).select_from(t, k, x, i).where(*where).group_by(posted)
        )
    }
    if query.status:
        where.append(posted if query.status == "posted" else ~posted)
    total = counts.get(query.status == "posted", 0) if query.status else sum(counts.values())
    order = (x.c.line_date, x.c.id, t.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = c.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return TransactionPage(
        items=load(ctx, [r[2] for r in page]),
        total=total,
        counts=StatusCounts(unposted=counts.get(False, 0), posted=counts.get(True, 0)),
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def search_all(ctx: Context, query: TransactionQuery) -> list[Transaction]:
    found: list[Transaction] = []
    cursor = None
    while True:
        page = search(ctx, query, cursor, paging.MAX_LIMIT)
        found += page.items
        cursor = page.next_cursor
        if cursor is None:
            return found


def load(ctx: Context, ids: Sequence[str]) -> list[Transaction]:
    c = ctx.connection
    t, k = schema.transaction, schema.transaction_link
    x, i, a = schema.source_line, schema.import_source, schema.account
    root = func.coalesce(t.c.merged_into_id, t.c.id)
    ledger: dict[str, list[tuple[bool, LedgerLine]]] = defaultdict(list)
    detail_ids: dict[str, list[str]] = defaultdict(list)
    rows = c.execute(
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
        .where(root.in_(ids))
        .order_by(x.c.line_date, x.c.id)
    ).all()
    origins = sources.load_origins(ctx, [r.id for r in rows if r.nature != "DETAIL"])
    for r in rows:
        if r.nature == "DETAIL":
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
        d.id: d for d in sources.load_lines(ctx, [n for ns in detail_ids.values() for n in ns])
    }
    entries = _entries(ctx, ids)
    related = _related(ctx, ids)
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
                is_card_refund=lines[0].direction == "IN" and lines[0].approval_no is not None,
                related=related.get(n),
            )
        )
    return result


def _related(ctx: Context, ids: Sequence[str]) -> dict[str, RelatedTransaction]:
    t = schema.transaction
    rows = ctx.connection.execute(
        select(t.c.id, t.c.related_transaction_id).where(
            t.c.id.in_(ids), t.c.related_transaction_id.is_not(None)
        )
    ).all()
    if not rows:
        return {}
    originals = {x.id: x for x in load(ctx, [r.related_transaction_id for r in rows])}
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


def _entries(ctx: Context, ids: Sequence[str]) -> dict[str, tuple[EntryRef, list[str]]]:
    """取引ごとの有効な仕訳と、口座のほかの科目の名前。"""
    g, e = schema.transaction_posting, schema.journal_entry
    x, a, i = schema.journal_line, schema.account, schema.import_source
    ledger_accounts = select(i.c.ledger_account_code).where(i.c.nature == "LEDGER")
    found: dict[str, tuple[EntryRef, list[str]]] = {}
    for r in ctx.connection.execute(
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


def get(ctx: Context, transaction_id: str) -> Transaction:
    found = load(ctx, [transaction_id])
    if not found:
        raise not_found("取引")
    return found[0]


# 仕訳


class PostingInput(Input):
    """entry か existing_entry_id の、どちらか 1 つを送る。"""

    entry: EntryContent | None = None
    existing_entry_id: str | None = None
    acknowledged_entry_ids: list[str] = Field(default=[], max_length=50)
    # 返金のとき、元の支払いの取引
    related_transaction_id: str | None = None
    # 額の大きい経費を、固定資産でないと確かめたとき
    asset_review: asset_candidates.AssetReviewInput | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.entry is None) == (self.existing_entry_id is None):
            raise ValueError("entry か existing_entry_id の、どちらか 1 つを送ってください")
        return self


class PostingResult(Output):
    transaction: Transaction
    entry: JournalEntry


def post(ctx: Context, transaction_id: str, data: PostingInput) -> PostingResult:
    transaction = get(ctx, transaction_id)
    if transaction.entry:
        raise conflict(
            "already_posted", "この取引には仕訳があります", entry_id=transaction.entry.id
        )
    if data.entry is not None:
        lines = data.entry.lines
        check_entry_year(transaction, data.entry.entry_date)
        check_ledger_amounts(transaction, [(x.account_code, x.side, x.amount) for x in lines])
        check_duplicates(ctx, transaction, data.acknowledged_entry_ids)
        _check_payables(ctx, transaction, data.entry, data.acknowledged_entry_ids)
        with errors_under("/entry"):
            entry_id = journal.post(ctx, data.entry, kind="NORMAL")
        _check_asset(ctx, entry_id, data.asset_review)
    else:
        entry_id = str(data.existing_entry_id)
        entry = journal.get_entry(ctx, entry_id)
        # 固定資産の売却など、ほかの機能が作った仕訳にも対応させられる
        if entry.transactions or entry.reversed_by or entry.kind != "NORMAL":
            raise conflict("already_posted", "この仕訳は、取引に対応させられません")
        journal.open_year(ctx, entry.entry_date)
        check_entry_year(transaction, entry.entry_date)
        check_ledger_amounts(transaction, [(x.account_code, x.side, x.amount) for x in entry.lines])
    attach(ctx, transaction_id, entry_id, created=data.entry is not None)
    if data.related_transaction_id:
        _relate(ctx, transaction, data.related_transaction_id)
    return PostingResult(
        transaction=get(ctx, transaction_id), entry=journal.get_entry(ctx, entry_id)
    )


def _check_asset(
    ctx: Context, entry_id: str, review: asset_candidates.AssetReviewInput | None
) -> None:
    found = asset_candidates.of_entries(ctx, [entry_id])
    if not found:
        return
    if review is None:
        raise conflict(
            asset_candidates.CODE,
            asset_candidates.TITLE,
            items=[x.model_dump(mode="json") for x in found],
        )
    asset_candidates.record(ctx, entry_id, review)


def _relate(ctx: Context, transaction: Transaction, original_id: str) -> None:
    """返金の取引から、元の支払いを指す。"""
    original = get(ctx, _root(ctx, original_id))
    sources_ = {x.source_id for x in original.ledger_lines}
    if (
        transaction.direction != "IN"
        or original.direction != "OUT"
        or transaction.ledger_lines[0].source_id not in sources_
    ):
        raise unprocessable(
            "invalid_related_transaction",
            "返金の元になる支払いではありません",
            [("/related_transaction_id", "同じ口座の出金を選んでください")],
        )
    t = schema.transaction
    ctx.connection.execute(
        t.update().where(t.c.id == transaction.id).values(related_transaction_id=original.id)
    )
    ctx.audit(
        "transaction", transaction.id, "UPDATE", None, {"related_transaction_id": original.id}
    )


def check_duplicates(ctx: Context, transaction: Transaction, acknowledged: Sequence[str]) -> None:
    duplicates = [i for i in existing_entry_ids(ctx, transaction) if i not in acknowledged]
    if duplicates:
        raise conflict(
            "possible_duplicate",
            "同じ動きを表す仕訳が、すでに登録されている可能性があります",
            entry_ids=duplicates,
        )


def _check_payables(
    ctx: Context, transaction: Transaction, entry: EntryContent, acknowledged: Sequence[str]
) -> None:
    """計上済みの未払金と同じ額の支払いを、もう一度経費にしていないこと。"""
    if transaction.direction != "OUT" or any(x.settles_line_id for x in entry.lines):
        return
    a = schema.account
    expenses = ctx.connection.execute(
        select(a.c.code).where(
            a.c.category == "EXPENSE",
            a.c.code.in_([x.account_code for x in entry.lines if x.side == "DEBIT"]),
        )
    ).first()
    if expenses is None:
        return
    found = [
        x.entry_id
        for x in liabilities.open_liabilities(ctx, until=transaction.line_date)
        if x.remaining_amount == transaction.amount and x.entry_id not in acknowledged
    ]
    if found:
        raise conflict(
            "possible_payment",
            "計上済みの未払金などと、同じ額の支払いです。経費にすると、2 回計上されます",
            entry_ids=found,
        )


def attach(ctx: Context, transaction_id: str, entry_id: str, *, created: bool) -> None:
    ctx.connection.execute(
        schema.transaction_posting.insert().values(
            id=new_id(),
            transaction_id=transaction_id,
            journal_entry_id=entry_id,
            is_entry_created=int(created),
        )
    )


def check_entry_year(transaction: Transaction, entry_date: date) -> None:
    """年が違うと、年末の口座の残高が帳簿と合わなくなる。"""
    if any(x.line_date.year != entry_date.year for x in transaction.ledger_lines):
        raise unprocessable(
            "entry_date_year_mismatch",
            "取引日が、明細と違う年です",
            [("/entry/entry_date", "明細と同じ年の日にしてください")],
        )


def check_ledger_amounts(transaction: Transaction, lines: Sequence[tuple[str, str, int]]) -> None:
    """口座の科目の行が、明細と同じ向きと額であること。"""
    net: dict[str, int] = defaultdict(int)
    for account, side, amount in lines:
        net[account] += amount if side == "DEBIT" else -amount
    errors = [
        (
            "/entry/lines",
            f"{x.account_name}の{'借方' if x.direction == 'IN' else '貸方'}を "
            f"{x.amount:,} 円にしてください",
        )
        for x in transaction.ledger_lines
        if net[x.account_code] != (x.amount if x.direction == "IN" else -x.amount)
    ]
    if errors:
        raise unprocessable(
            "source_amount_mismatch", "口座の科目の金額が、明細と一致しません", errors
        )


def existing_entry_ids(ctx: Context, transaction: Transaction) -> list[str]:
    """この取引と同じ動きを表す可能性がある仕訳。

    同じ科目の額が一致し、日付が近い仕訳のうち、この口座の明細にまだ対応していないもの。
    もう一方の口座の取引から作った、口座間の移動の仕訳も含む。
    """
    g, k = schema.transaction_posting, schema.transaction_link
    t, s = schema.transaction, schema.source_line
    e, x = schema.journal_entry, schema.journal_line
    other = e.alias()
    found: list[str] = []
    for line in transaction.ledger_lines:
        signed = func.sum(func.iif(x.c.side == "DEBIT", x.c.amount, -x.c.amount))
        same_account = exists().where(
            g.c.journal_entry_id == e.c.id,
            g.c.released_at.is_(None),
            or_(t.c.id == g.c.transaction_id, t.c.merged_into_id == g.c.transaction_id),
            k.c.transaction_id == t.c.id,
            k.c.unlinked_at.is_(None),
            s.c.id == k.c.source_line_id,
            s.c.source_id == line.source_id,
        )
        rows = ctx.connection.execute(
            select(e.c.id)
            .join(x, and_(x.c.entry_id == e.c.id, x.c.account_code == line.account_code))
            .where(
                e.c.state == "POSTED",
                e.c.kind == "NORMAL",
                func.abs(
                    func.julianday(e.c.entry_date) - func.julianday(line.line_date.isoformat())
                )
                <= NEAR_DAYS,
                ~exists().where(other.c.reverses_entry_id == e.c.id),
                ~same_account,
            )
            .group_by(e.c.id)
            .having(signed == (line.amount if line.direction == "IN" else -line.amount))
            .order_by(e.c.entry_date, e.c.entry_no)
        ).scalars()
        found += [i for i in rows if i not in found]
    return found


def release(ctx: Context, transaction_id: str) -> Transaction:
    """手で登録した仕訳との対応だけを外す。"""
    transaction = get(ctx, transaction_id)
    g = schema.transaction_posting
    row = ctx.connection.execute(
        select(g).where(g.c.transaction_id == transaction_id, g.c.released_at.is_(None))
    ).one_or_none()
    if row is None or transaction.entry is None:
        raise conflict("not_posted", "この取引には仕訳がありません")
    if row.is_entry_created:
        raise conflict(
            "entry_created_from_transaction",
            "取引から作った仕訳です。仕訳を取り消してください",
            entry_id=row.journal_entry_id,
        )
    journal.open_year(ctx, journal.get_entry(ctx, row.journal_entry_id).entry_date)
    ctx.connection.execute(g.update().where(g.c.id == row.id).values(released_at=now_utc()))
    return get(ctx, transaction_id)


# 仕訳の訂正と取り消し


def reverse_entry(ctx: Context, entry_id: str, data: ReversalInput) -> JournalEntry:
    journal.changeable(ctx, entry_id)
    return journal.get_entry(ctx, journal.reverse(ctx, entry_id, data.reason))


def correct_entry(ctx: Context, entry_id: str, data: CorrectionInput) -> CorrectionResult:
    """反対仕訳と正しい仕訳を追加し、取引との対応と証憑を新しい仕訳に移す。"""
    before = journal.changeable(ctx, entry_id)
    g = schema.transaction_posting
    posting = ctx.connection.execute(
        select(g).where(g.c.journal_entry_id == entry_id, g.c.released_at.is_(None))
    ).one_or_none()
    if posting:
        transaction = get(ctx, posting.transaction_id)
        check_entry_year(transaction, data.entry.entry_date)
        check_ledger_amounts(
            transaction, [(x.account_code, x.side, x.amount) for x in data.entry.lines]
        )
    reversal_id = journal.reverse(ctx, entry_id, data.reason)
    documents = [d.id for d in before.documents]
    with errors_under("/entry"):
        new_entry_id = journal.post(
            ctx,
            data.entry.model_copy(update={"document_ids": documents + data.entry.document_ids}),
            kind="NORMAL" if before.kind == "NORMAL" else "ADJUSTMENT",
            corrects=entry_id,
            reason=data.reason,
            adjustment_type=before.adjustment_type,
            target_year=before.target_year,
        )
    asset_candidates.keep(ctx, entry_id, new_entry_id)
    if posting:
        attach(ctx, posting.transaction_id, new_entry_id, created=bool(posting.is_entry_created))
    return CorrectionResult(
        reversal=journal.get_entry(ctx, reversal_id), entry=journal.get_entry(ctx, new_entry_id)
    )


# 利用明細の結び付け


class LinkInput(Input):
    transaction_id: str


class LinkResult(Output):
    transaction: Transaction
    line: sources.SourceLine
    # 明細から見た、取引の日付と金額の差
    days_apart: int
    amount_difference: int


def link_line(ctx: Context, line_id: str, data: LinkInput) -> LinkResult:
    line = sources.get_line(ctx, line_id)
    if line.nature != "DETAIL":
        raise unprocessable("not_linkable", "利用明細だけを結び付けられます")
    if line.transaction_id:
        raise conflict("already_linked", "この明細は、結び付け済みです")
    transaction = get(ctx, _root(ctx, data.transaction_id))
    parent = sources.get_source(ctx, line.source_id).parent_source_id
    base = next((x for x in transaction.ledger_lines if x.source_id == parent), None)
    if base is None:
        raise unprocessable(
            "source_not_parent",
            "この利用明細の支払いに使う口座の取引ではありません",
            [("/transaction_id", "親の取込元の取引を選んでください")],
        )
    x = schema.source_line
    ctx.connection.execute(
        x.update().where(x.c.id == line_id).values(excluded_at=None, excluded_reason=None)
    )
    _link(ctx, transaction.id, line_id)
    return LinkResult(
        transaction=get(ctx, transaction.id),
        line=sources.get_line(ctx, line_id),
        days_apart=(base.line_date - line.line_date).days,
        amount_difference=base.amount - line.amount,
    )


def unlink_line(ctx: Context, line_id: str) -> sources.SourceLine:
    line = sources.get_line(ctx, line_id)
    if line.nature != "DETAIL":
        raise unprocessable("not_linkable", "口座やカードの明細の結び付けは取り消せません")
    if line.transaction_id is None:
        raise conflict("not_linked", "この明細は、結び付いていません")
    k = schema.transaction_link
    ctx.connection.execute(
        k.update()
        .where(k.c.source_line_id == line_id, k.c.unlinked_at.is_(None))
        .values(unlinked_at=now_utc(), unlinked_by=ctx.actor)
    )
    return sources.get_line(ctx, line_id)


def auto_link(ctx: Context, source_id: str) -> int:
    """source_id の口座の支払いに、その利用明細を、承認番号で結び付ける。

    承認番号と金額と向きが同じで、日付が近い明細が、互いに 1 つずつに決まるときだけ結び付ける。
    利用者が取り消した組は、もう一度結び付けない。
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
    rows = ctx.connection.execute(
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
                <= AUTO_LINK_DAYS,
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
    per_line, per_payment = Counter(r[0] for r in rows), Counter(r[1] for r in rows)
    count = 0
    for line_id, transaction_id, is_refused in rows:
        if per_line[line_id] == per_payment[transaction_id] == 1 and not is_refused:
            _link(ctx, _root(ctx, transaction_id), line_id, actor=sources.AUTO_LINK_ACTOR)
            count += 1
    return count


def unposted_of(ctx: Context, line_ids: Sequence[str]) -> list[str]:
    """口座の明細の、まだ仕訳していない取引。"""
    t, k, x = schema.transaction, schema.transaction_link, schema.source_line
    i = schema.import_source
    return list(
        ctx.connection.execute(
            select(t.c.id)
            .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
            .join(x, x.c.id == k.c.source_line_id)
            .join(i, and_(i.c.id == x.c.source_id, i.c.nature == "LEDGER"))
            .where(x.c.id.in_(line_ids), t.c.merged_into_id.is_(None), ~_posted(t.c.id))
            .order_by(x.c.line_date, x.c.id)
        ).scalars()
    )


def move_link(ctx: Context, old_line_id: str, new_line_id: str) -> None:
    """確定前の明細の結び付けを、確定後の明細に移す。"""
    k = schema.transaction_link
    where = (k.c.source_line_id == old_line_id, k.c.unlinked_at.is_(None))
    row = ctx.connection.execute(select(k).where(*where)).one_or_none()
    if row is None:
        return
    ctx.connection.execute(
        k.update().where(*where).values(unlinked_at=now_utc(), unlinked_by=ctx.actor)
    )
    _link(ctx, row.transaction_id, new_line_id, actor=row.linked_by)


def return_link(ctx: Context, from_line_id: str, to_line_id: str) -> None:
    """move_link で移した結び付けを、もとの明細に戻す。移した後に結び直していれば、変えない。"""
    k = schema.transaction_link
    before = select(k.c.transaction_id).where(k.c.source_line_id == to_line_id)
    if ctx.connection.execute(
        select(k.c.id).where(
            k.c.source_line_id == from_line_id,
            k.c.unlinked_at.is_(None),
            k.c.transaction_id.in_(before),
        )
    ).first():
        move_link(ctx, from_line_id, to_line_id)


def create_for_line(ctx: Context, line_id: str) -> str:
    """口座の明細 1 件から、取引を 1 つ作って結び付ける。"""
    transaction_id = new_id()
    ctx.connection.execute(schema.transaction.insert().values(id=transaction_id))
    _link(ctx, transaction_id, line_id)
    return transaction_id


def _link(ctx: Context, transaction_id: str, line_id: str, *, actor: str | None = None) -> None:
    ctx.connection.execute(
        schema.transaction_link.insert().values(
            id=new_id(),
            transaction_id=transaction_id,
            source_line_id=line_id,
            linked_at=now_utc(),
            linked_by=actor or ctx.actor,
        )
    )


def _row(ctx: Context, transaction_id: str) -> Row[Any]:
    t = schema.transaction
    row = ctx.connection.execute(select(t).where(t.c.id == transaction_id)).one_or_none()
    if row is None:
        raise not_found("取引")
    return row


def _root(ctx: Context, transaction_id: str) -> str:
    row = _row(ctx, transaction_id)
    return str(row.merged_into_id or row.id)


# 口座間の移動


class MergeInput(Input):
    other_transaction_id: str


def merge(ctx: Context, transaction_id: str, data: MergeInput) -> Transaction:
    """2 つの口座の取引を 1 つにまとめる。仕訳がある方を残す。"""
    first, second = get(ctx, transaction_id), get(ctx, data.other_transaction_id)
    if first.id == second.id:
        raise unprocessable("same_source", "同じ取引は、まとめられません")
    if first.is_merged or second.is_merged:
        raise conflict("already_merged", "ほかの取引とまとめてあります")
    a, b = first.ledger_lines[0], second.ledger_lines[0]
    if a.source_id == b.source_id:
        raise unprocessable("same_source", "同じ口座の取引は、別のお金の動きです")
    if a.direction == b.direction:
        raise unprocessable("same_direction", "入金と出金の組だけをまとめられます")
    if a.line_date.year != b.line_date.year:
        raise unprocessable(
            "crosses_year",
            "年をまたぐ移動はまとめず、それぞれ相手の科目を「資金移動中」にしてください",
        )
    if first.entry and second.entry:
        raise conflict("both_posted", "両方に仕訳があります。片方の仕訳を先に取り消してください")
    kept, merged = (second, first) if second.entry else (first, second)
    if kept.entry:
        entry = journal.get_entry(ctx, kept.entry.id)
        both = kept.model_copy(update={"ledger_lines": [a, b]})
        check_ledger_amounts(both, [(x.account_code, x.side, x.amount) for x in entry.lines])
    t = schema.transaction
    ctx.connection.execute(t.update().where(t.c.id == merged.id).values(merged_into_id=kept.id))
    ctx.audit("transaction", merged.id, "UPDATE", None, {"merged_into_id": kept.id})
    return get(ctx, kept.id)


def unmerge(ctx: Context, transaction_id: str) -> Transaction:
    transaction = get(ctx, transaction_id)
    if not transaction.is_merged:
        raise conflict("not_merged", "まとめた取引ではありません")
    if transaction.entry:
        raise conflict(
            "already_posted", "先に仕訳を取り消してください", entry_id=transaction.entry.id
        )
    t = schema.transaction
    ctx.connection.execute(
        t.update().where(t.c.merged_into_id == transaction_id).values(merged_into_id=None)
    )
    ctx.audit("transaction", transaction_id, "UPDATE", {"is_merged": True}, {"is_merged": False})
    return get(ctx, transaction_id)
