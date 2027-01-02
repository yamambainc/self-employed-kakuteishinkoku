from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import Field

from books.api.deps import (
    PAGE_LIMIT,
    Amount,
    CommandsDep,
    Cursor,
    DryRun,
    IdempotencyKey,
    Limit,
    ReadContext,
)
from books.types.bulk_reversals import (
    BulkReversalInput,
    BulkReversalResult,
    BulkReversalTargets,
    ReversalCheck,
)
from books.types.document_handling import (
    DocumentHandlingInput,
    DocumentHandlingResult,
    DocumentStatus,
)
from books.types.journal import (
    CorrectionInput,
    CorrectionResult,
    DocumentCandidateQuery,
    DocumentCandidates,
    DocumentMatch,
    DocumentMatchQuery,
    EntryInput,
    EntryPage,
    EntryQuery,
    JournalEntry,
    ReversalInput,
)
from books.types.values import MAX_AMOUNT
from books.usecase import bulk_reversals, closing, document_handling, journal, transactions

router = APIRouter(prefix="/journal-entries", tags=["仕訳"])


@router.get("", operation_id="listJournalEntries", summary="仕訳の検索")
def search(
    ctx: ReadContext,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    min_amount: Amount = None,
    max_amount: Amount = None,
    partner_id: str | None = None,
    account_code: str | None = None,
    account_category: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"] | None = None,
    posted_from: date | None = None,
    posted_to: date | None = None,
    has_document: bool | None = None,
    document_status: DocumentStatus | None = None,
    actor: str | None = None,
    q: str | None = None,
    effective_only: bool = False,
    mismatched_year: Annotated[
        int | None, Query(ge=2000, le=2100, description="この年分の設定と合わない仕訳だけにする")
    ] = None,
    cursor: Cursor = None,
    limit: Limit = PAGE_LIMIT,
) -> EntryPage:
    query = EntryQuery(
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        partner_id=partner_id,
        account_code=account_code,
        account_category=account_category,
        posted_from=posted_from,
        posted_to=posted_to,
        has_document=has_document,
        document_status=document_status,
        actor=actor,
        q=q,
        effective_only=effective_only,
        ids=frozenset(closing.mismatched_entries(ctx, mismatched_year))
        if mismatched_year
        else None,
    )
    return journal.search_entries(ctx, query, cursor, limit)


@router.post(
    "",
    operation_id="createJournalEntry",
    summary="仕訳の登録",
    status_code=201,
    response_model=JournalEntry,
)
def create(
    body: EntryInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: journal.create_entry(ctx, body), dry_run=dry_run
    )


@router.post(
    "/document-handling",
    operation_id="decideDocumentHandling",
    summary="証憑の無い経費の扱い",
    response_model=DocumentHandlingResult,
)
def decide_document_handling(
    body: DocumentHandlingInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: document_handling.decide(ctx, body), status=200
    )


@router.post(
    "/bulk-reversal",
    operation_id="reverseJournalEntries",
    summary="まとめた取り消し",
    response_model=BulkReversalResult,
)
def reverse_all(
    body: BulkReversalInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: bulk_reversals.reverse(ctx, body), status=200
    )


@router.post(
    "/bulk-reversal/check",
    operation_id="checkJournalEntryReversals",
    summary="まとめて取り消せるかの確認",
)
def check_reversals(body: BulkReversalTargets, ctx: ReadContext) -> ReversalCheck:
    return bulk_reversals.check(ctx, body)


@router.get(
    "/document-candidates",
    operation_id="listDocumentCandidates",
    summary="証憑を結び付ける仕訳の候補",
)
def document_candidates(
    ctx: ReadContext,
    day: Annotated[date | None, Query(alias="date", description="証憑の取引日")] = None,
    amount: Annotated[int | None, Query(ge=0, le=MAX_AMOUNT, description="証憑の金額")] = None,
    q: Annotated[str | None, Query(description="摘要と取引先の名前の部分一致")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DocumentCandidates:
    query = DocumentCandidateQuery(day=day, amount=amount, q=q)
    return journal.document_candidates(ctx, query, limit)


@router.get(
    "/document-match",
    operation_id="matchDocument",
    summary="証憑の金額と一致する仕訳",
)
def document_match(
    ctx: ReadContext,
    amount: Annotated[
        list[Annotated[int, Field(gt=0, le=MAX_AMOUNT)]],
        Query(min_length=1, max_length=3, description="証憑の金額。らしいものから並べる"),
    ],
    day: Annotated[date | None, Query(alias="date", description="証憑の取引日")] = None,
) -> DocumentMatch:
    return journal.match_document(ctx, DocumentMatchQuery(amounts=amount, day=day))


@router.get("/{entry_id}", operation_id="getJournalEntry", summary="仕訳の取得")
def get(entry_id: str, ctx: ReadContext) -> JournalEntry:
    return journal.get_entry(ctx, entry_id)


@router.post(
    "/{entry_id}/correct",
    operation_id="correctJournalEntry",
    summary="仕訳の訂正",
    status_code=201,
    response_model=CorrectionResult,
)
def correct(
    entry_id: str,
    body: CorrectionInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: transactions.correct_entry(ctx, entry_id, body),
        dry_run=dry_run,
    )


@router.post(
    "/{entry_id}/reverse",
    operation_id="reverseJournalEntry",
    summary="仕訳の取り消し",
    status_code=201,
    response_model=JournalEntry,
)
def reverse(
    entry_id: str,
    body: ReversalInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: transactions.reverse_entry(ctx, entry_id, body),
        dry_run=dry_run,
    )
