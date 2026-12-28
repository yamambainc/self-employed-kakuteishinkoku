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
from books.domain.statement import Direction
from books.types.bulk_posting import (
    BulkPostingInput,
    BulkPostingResult,
    GroupBy,
    GroupDetail,
    TransactionGroupList,
)
from books.types.suggestions import SuggestionList
from books.types.transactions import (
    MergeInput,
    PostingInput,
    PostingResult,
    Transaction,
    TransactionPage,
    TransactionQuery,
)
from books.usecase import bulk_posting, suggestions, transactions

router = APIRouter(tags=["取引"])
DateFrom = Annotated[date | None, Query(alias="from")]
DateTo = Annotated[date | None, Query(alias="to")]


@router.get("/transactions", operation_id="listTransactions", summary="取引の検索")
def search(
    ctx: ReadContext,
    status: Literal["unposted", "posted"] | None = None,
    source_id: str | None = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    min_amount: Amount = None,
    max_amount: Amount = None,
    q: str | None = None,
    cursor: Cursor = None,
    limit: Limit = PAGE_LIMIT,
) -> TransactionPage:
    query = TransactionQuery(
        status=status,
        source_id=source_id,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        q=q,
    )
    return transactions.search(ctx, query, cursor, limit)


@router.get(
    "/transaction-groups", operation_id="listTransactionGroups", summary="相手ごとの未仕訳の取引"
)
def groups(
    ctx: ReadContext, date_from: DateFrom = None, date_to: DateTo = None
) -> TransactionGroupList:
    return bulk_posting.list_groups(ctx, date_from, date_to)


@router.get(
    "/transaction-groups/transactions",
    operation_id="getTransactionGroup",
    summary="1 つの相手の未仕訳の取引と、仕訳の候補",
)
def group(
    ctx: ReadContext,
    name: Annotated[str, Query(max_length=1000)],
    direction: Direction,
    by: GroupBy = "NAME",
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> GroupDetail:
    return bulk_posting.get_group(ctx, by, name, direction, date_from, date_to)


@router.post(
    "/transactions/bulk-posting",
    operation_id="postTransactions",
    summary="同じ相手の取引をまとめて仕訳",
    status_code=201,
    response_model=BulkPostingResult,
)
def post_all(
    body: BulkPostingInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: bulk_posting.post(ctx, body), dry_run=dry_run
    )


@router.get("/transactions/{transaction_id}", operation_id="getTransaction", summary="取引の取得")
def get(transaction_id: str, ctx: ReadContext) -> Transaction:
    return transactions.get(ctx, transaction_id)


@router.get(
    "/transactions/{transaction_id}/suggestions",
    operation_id="listSuggestions",
    summary="仕訳の候補",
)
def suggest(transaction_id: str, ctx: ReadContext) -> SuggestionList:
    return suggestions.suggest(ctx, transaction_id)


@router.post(
    "/transactions/{transaction_id}/posting",
    operation_id="postTransaction",
    summary="取引の仕訳",
    status_code=201,
    response_model=PostingResult,
)
def post(
    transaction_id: str,
    body: PostingInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: transactions.post(ctx, transaction_id, body),
        dry_run=dry_run,
    )


@router.post(
    "/transactions/{transaction_id}/posting/release",
    operation_id="releasePosting",
    summary="登録済みの仕訳との対応を外す",
    response_model=Transaction,
)
def release(transaction_id: str, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(
        idempotency_key, None, lambda ctx: transactions.release(ctx, transaction_id), status=200
    )


@router.post(
    "/transactions/{transaction_id}/merge",
    operation_id="mergeTransactions",
    summary="口座間の移動のまとめ",
    response_model=Transaction,
)
def merge(
    transaction_id: str,
    body: MergeInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: transactions.merge(ctx, transaction_id, body),
        status=200,
    )


@router.post(
    "/transactions/{transaction_id}/unmerge",
    operation_id="unmergeTransaction",
    summary="口座間の移動のまとめの取り消し",
    response_model=Transaction,
)
def unmerge(transaction_id: str, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(
        idempotency_key, None, lambda ctx: transactions.unmerge(ctx, transaction_id), status=200
    )
