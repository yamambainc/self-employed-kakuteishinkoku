from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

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
from books.types.journal import (
    CorrectionInput,
    CorrectionResult,
    EntryInput,
    EntryPage,
    EntryQuery,
    JournalEntry,
    ReversalInput,
)
from books.usecase import closing, journal, transactions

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
