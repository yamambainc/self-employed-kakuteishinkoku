"""取引の検索、仕訳、明細の結び付け、口座間の移動のまとめ。"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date

from service_platform import paging
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, errors_under, not_found, unprocessable

from books.domain.statement import Direction, Nature
from books.store import accounts, source_lines
from books.store import transactions as store
from books.types.asset_candidates import AssetReviewInput
from books.types.journal import (
    CorrectionInput,
    CorrectionResult,
    EntryContent,
    JournalEntry,
    ReversalInput,
)
from books.types.sources import SourceLine
from books.types.transactions import (
    LineLinkInput,
    LinkCandidate,
    LinkCandidateList,
    LinkResult,
    MergeInput,
    PostingInput,
    PostingResult,
    Transaction,
    TransactionPage,
    TransactionQuery,
)
from books.usecase import (
    asset_candidates,
    document_handling,
    journal,
    liabilities,
    sources,
)
from books.usecase.context import Context

NEAR_DAYS = 7
# 利用明細と銀行の明細の日付は、処理の都合で前後にずれる
AUTO_LINK_DAYS = 3


def search(
    ctx: Context, query: TransactionQuery, cursor: str | None, limit: int
) -> TransactionPage:
    return store.search(ctx.connection, query, cursor, limit)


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
    return store.load(ctx.connection, ids)


def get(ctx: Context, transaction_id: str) -> Transaction:
    found = load(ctx, [transaction_id])
    if not found:
        raise not_found("取引")
    return found[0]


# 仕訳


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


def _check_asset(ctx: Context, entry_id: str, review: AssetReviewInput | None) -> None:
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
        transaction.direction != Direction.IN
        or original.direction != Direction.OUT
        or transaction.ledger_lines[0].source_id not in sources_
    ):
        raise unprocessable(
            "invalid_related_transaction",
            "返金の元になる支払いではありません",
            [("/related_transaction_id", "同じ口座の出金を選んでください")],
        )
    store.set_related(ctx.connection, transaction.id, original.id)
    ctx.audit(
        "transaction", transaction.id, "UPDATE", None, {"related_transaction_id": original.id}
    )


def check_duplicates(ctx: Context, transaction: Transaction, acknowledged: Sequence[str]) -> None:
    existing = existing_entry_ids(ctx, [transaction]).get(transaction.id, [])
    duplicates = [i for i in existing if i not in acknowledged]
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
    if transaction.direction != Direction.OUT or any(x.settles_line_id for x in entry.lines):
        return
    expenses = {a.code for a in accounts.registered(ctx.connection) if a.category == "EXPENSE"}
    if not any(x.side == "DEBIT" and x.account_code in expenses for x in entry.lines):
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
    store.insert_posting(
        ctx.connection, new_id(), transaction_id, entry_id, is_entry_created=created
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
        if net[x.account_code] != (x.amount if x.direction == Direction.IN else -x.amount)
    ]
    if errors:
        raise unprocessable(
            "source_amount_mismatch", "口座の科目の金額が、明細と一致しません", errors
        )


def existing_entry_ids(ctx: Context, found: Sequence[Transaction]) -> dict[str, list[str]]:
    """取引の ID ごとの、同じ動きを表す可能性がある仕訳。無ければ、ID も入れない。"""
    return store.possible_entry_ids(ctx.connection, found, NEAR_DAYS)


def release(ctx: Context, transaction_id: str) -> Transaction:
    """手で登録した仕訳との対応だけを外す。"""
    transaction = get(ctx, transaction_id)
    posting = store.posting_of(ctx.connection, transaction_id)
    if posting is None or transaction.entry is None:
        raise conflict("not_posted", "この取引には仕訳がありません")
    if posting.is_entry_created:
        raise conflict(
            "entry_created_from_transaction",
            "取引から作った仕訳です。仕訳を取り消してください",
            entry_id=posting.entry_id,
        )
    journal.open_year(ctx, journal.get_entry(ctx, posting.entry_id).entry_date)
    store.release_posting(ctx.connection, posting.id, now_utc())
    return get(ctx, transaction_id)


# 仕訳の訂正と取り消し


def reverse_entry(ctx: Context, entry_id: str, data: ReversalInput) -> JournalEntry:
    journal.changeable(ctx, entry_id)
    return journal.get_entry(ctx, journal.reverse(ctx, entry_id, data.reason))


def correct_entry(ctx: Context, entry_id: str, data: CorrectionInput) -> CorrectionResult:
    """反対仕訳と正しい仕訳を追加し、取引との対応と証憑を新しい仕訳に移す。"""
    before = journal.changeable(ctx, entry_id)
    posting = store.posting_of_entry(ctx.connection, entry_id)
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
    document_handling.keep(ctx, entry_id, new_entry_id)
    if posting:
        attach(ctx, posting.transaction_id, new_entry_id, created=posting.is_entry_created)
    return CorrectionResult(
        reversal=journal.get_entry(ctx, reversal_id), entry=journal.get_entry(ctx, new_entry_id)
    )


# 利用明細の結び付け


def link_candidates(
    ctx: Context, line_id: str, date_from: date | None, date_to: date | None
) -> LinkCandidateList:
    """結び付ける取引の候補。承認番号、金額、日付の順に、近いものを先に並べる。"""
    line = sources.get_line(ctx, line_id)
    if line.nature != Nature.DETAIL:
        raise unprocessable("not_linkable", "利用明細だけを結び付けられます")
    query = TransactionQuery(
        source_id=sources.get_source(ctx, line.source_id).parent_source_id,
        date_from=date_from,
        date_to=date_to,
    )
    found = [
        LinkCandidate(
            transaction=x,
            has_same_approval_no=line.approval_no is not None
            and any(y.approval_no == line.approval_no for y in x.ledger_lines),
            days_apart=(x.line_date - line.line_date).days,
            amount_difference=x.amount - line.amount,
        )
        for x in search_all(ctx, query)
        if x.direction == line.direction
    ]
    found.sort(
        key=lambda x: (not x.has_same_approval_no, abs(x.amount_difference), abs(x.days_apart))
    )
    return LinkCandidateList(items=found)


def link_line(ctx: Context, line_id: str, data: LineLinkInput) -> LinkResult:
    line = sources.get_line(ctx, line_id)
    if line.nature != Nature.DETAIL:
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
    source_lines.include(ctx.connection, line_id)
    _link(ctx, transaction.id, line_id)
    return LinkResult(
        transaction=get(ctx, transaction.id),
        line=sources.get_line(ctx, line_id),
        days_apart=(base.line_date - line.line_date).days,
        amount_difference=base.amount - line.amount,
    )


def unlink_line(ctx: Context, line_id: str) -> SourceLine:
    line = sources.get_line(ctx, line_id)
    if line.nature != Nature.DETAIL:
        raise unprocessable("not_linkable", "口座やカードの明細の結び付けは取り消せません")
    if line.transaction_id is None:
        raise conflict("not_linked", "この明細は、結び付いていません")
    _unlink(ctx, line_id)
    return sources.get_line(ctx, line_id)


def auto_link(ctx: Context, source_id: str) -> int:
    """source_id の口座の支払いに、その利用明細を、承認番号で結び付ける。

    承認番号と金額と向きが同じで、日付が近い明細が、互いに 1 つずつに決まるときだけ結び付ける。
    利用者が取り消した組は、もう一度結び付けない。
    """
    found = store.approval_matches(ctx.connection, source_id, AUTO_LINK_DAYS)
    per_line = Counter(x.line_id for x in found)
    per_payment = Counter(x.transaction_id for x in found)
    count = 0
    for x in found:
        if per_line[x.line_id] == per_payment[x.transaction_id] == 1 and not x.is_refused:
            _link(ctx, _root(ctx, x.transaction_id), x.line_id, actor=source_lines.AUTO_LINK_ACTOR)
            count += 1
    return count


def unposted_of(ctx: Context, line_ids: Sequence[str]) -> list[str]:
    """口座の明細の、まだ仕訳していない取引。"""
    return store.unposted_of(ctx.connection, line_ids)


def move_link(ctx: Context, old_line_id: str, new_line_id: str) -> None:
    """確定前の明細の結び付けを、確定後の明細に移す。"""
    link = store.link_of(ctx.connection, old_line_id)
    if link is None:
        return
    _unlink(ctx, old_line_id)
    _link(ctx, link.transaction_id, new_line_id, actor=link.linked_by)


def return_link(ctx: Context, from_line_id: str, to_line_id: str) -> None:
    """move_link で移した結び付けを、もとの明細に戻す。移した後に結び直していれば、変えない。"""
    if store.is_linked_to_past_transaction(ctx.connection, from_line_id, to_line_id):
        move_link(ctx, from_line_id, to_line_id)


def create_for_lines(ctx: Context, line_ids: Sequence[str]) -> list[str]:
    """口座の明細 1 件ごとに、取引を 1 つ作って結び付ける。"""
    if not line_ids:
        return []
    created = [(new_id(), line_id) for line_id in line_ids]
    store.insert(ctx.connection, [transaction_id for transaction_id, _ in created])
    _link_all(ctx, created, ctx.actor)
    return [transaction_id for transaction_id, _ in created]


def _link(ctx: Context, transaction_id: str, line_id: str, *, actor: str | None = None) -> None:
    _link_all(ctx, [(transaction_id, line_id)], actor or ctx.actor)


def _link_all(ctx: Context, pairs: Sequence[tuple[str, str]], actor: str) -> None:
    store.insert_links(
        ctx.connection,
        [(new_id(), transaction_id, line_id) for transaction_id, line_id in pairs],
        linked_at=now_utc(),
        linked_by=actor,
    )


def _unlink(ctx: Context, line_id: str) -> None:
    store.unlink(ctx.connection, line_id, unlinked_at=now_utc(), unlinked_by=ctx.actor)


def _root(ctx: Context, transaction_id: str) -> str:
    found = store.root_of(ctx.connection, transaction_id)
    if found is None:
        raise not_found("取引")
    return found


# 口座間の移動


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
    store.merge(ctx.connection, merged.id, kept.id)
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
    store.unmerge(ctx.connection, transaction_id)
    ctx.audit("transaction", transaction_id, "UPDATE", {"is_merged": True}, {"is_merged": False})
    return get(ctx, transaction_id)
