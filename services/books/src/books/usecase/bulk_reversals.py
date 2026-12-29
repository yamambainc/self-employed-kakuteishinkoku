"""選んだ仕訳を、まとめて取り消す。"""

from collections.abc import Sequence

from service_platform.problems import Problem, conflict, not_found

from books.store import journal as store
from books.types.bulk_reversals import (
    BulkReversalInput,
    BulkReversalResult,
    BulkReversalTargets,
    ReversalCheck,
    ReversalObstacle,
)
from books.types.journal import EntryRef, JournalEntry
from books.usecase import journal
from books.usecase.context import Context
from books.usecase.years import list_years


def check(ctx: Context, data: BulkReversalTargets) -> ReversalCheck:
    entries = _load(ctx, data)
    obstacles = _find_obstacles(ctx, entries)
    blocked = {x.entry_id for x in obstacles}
    left = [x.id for x in entries if x.id not in blocked]
    return ReversalCheck(
        obstacles=obstacles, transaction_count=store.posting_count(ctx.connection, left)
    )


def reverse(ctx: Context, data: BulkReversalInput) -> BulkReversalResult:
    """すべてに反対仕訳を追加する。1 件でも取り消せなければ、どれも変えない。"""
    entries = _load(ctx, data)
    if obstacles := _find_obstacles(ctx, entries):
        raise conflict(
            "bulk_not_possible",
            f"取り消せない仕訳が {len(obstacles)} 件あります。選択から外してください",
            entries=[x.model_dump(mode="json") for x in obstacles],
        )
    count = store.posting_count(ctx.connection, [x.id for x in entries])
    journal.add_reversals(ctx, entries, data.reason)
    return BulkReversalResult(reversed_count=len(entries), transaction_count=count)


def _load(ctx: Context, data: BulkReversalTargets) -> list[JournalEntry]:
    """帳簿の順の仕訳。同じ ID は 1 件とする。"""
    entry_ids = list(dict.fromkeys(data.entry_ids))
    entries = journal.load_entries(ctx, entry_ids)
    if len(entries) < len(entry_ids):
        raise not_found("仕訳")
    return sorted(entries, key=lambda x: (x.entry_date, x.entry_no))


def _find_obstacles(ctx: Context, entries: Sequence[JournalEntry]) -> list[ReversalObstacle]:
    years = {y.year: y for y in list_years(ctx).items}
    payments = store.active_payments(ctx.connection, [x.id for x in entries])
    reasons: dict[str, Problem] = {}
    for entry in entries:
        if problem := journal.managed_reason(entry) or journal.fixed_reason(entry, years):
            reasons[entry.id] = problem

    def remaining(entry_id: str) -> list[EntryRef]:
        """一緒に取り消さない支払い。"""
        return [x for x in payments.get(entry_id, []) if x.id not in reversible]

    # 支払いを取り消せないと、その計上も取り消せない。計上が別の計上の支払いのこともあるので、
    # 減らなくなるまで調べる
    reversible = {x.id for x in entries} - reasons.keys()
    while unpaid := {x for x in reversible if remaining(x)}:
        reversible -= unpaid
    for entry in entries:
        if entry.id not in reasons and (problem := journal.payments_reason(remaining(entry.id))):
            reasons[entry.id] = problem
    return [
        ReversalObstacle(
            entry_id=x.id,
            entry_no=x.entry_no,
            code=reasons[x.id].code,
            message=reasons[x.id].title,
            managed_by=reasons[x.id].extra.get("managed_by"),
            payments=remaining(x.id) if reasons[x.id].code == "has_settlements" else [],
        )
        for x in entries
        if x.id in reasons
    ]
