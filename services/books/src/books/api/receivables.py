from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from service_platform.clock import today_jst

from books.api.deps import CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
from books.types.liabilities import OpenLiabilityList
from books.types.receivables import (
    Invoice,
    InvoiceInput,
    InvoiceList,
    InvoicePatch,
    WithholdingList,
)
from books.types.settlements import (
    CandidateList,
    ReceiptList,
    SettlementInput,
    SettlementResult,
    SuggestedAllocation,
)
from books.types.values import MAX_AMOUNT, VoidInput
from books.usecase import liabilities, receivables, settlements

router = APIRouter(tags=["売掛金"])


@router.get("/invoices", operation_id="listInvoices", summary="請求の一覧と残高")
def list_invoices(
    ctx: ReadContext,
    as_of: Annotated[date | None, Query(description="残高を見る日。省くと今日")] = None,
    partner_id: str | None = None,
    open_only: bool = False,
) -> InvoiceList:
    return receivables.list_invoices(
        ctx, as_of or today_jst(), partner_id=partner_id, open_only=open_only
    )


@router.post(
    "/invoices",
    operation_id="createInvoice",
    summary="請求の登録",
    status_code=201,
    response_model=Invoice,
)
def create_invoice(
    body: InvoiceInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: receivables.create_invoice(ctx, body), dry_run=dry_run
    )


@router.get("/invoices/{invoice_id}", operation_id="getInvoice", summary="請求の取得")
def get_invoice(invoice_id: str, ctx: ReadContext) -> Invoice:
    return receivables.get_invoice(ctx, invoice_id)


@router.get(
    "/invoices/{invoice_id}/suggested-allocation",
    operation_id="suggestAllocation",
    summary="請求を選んだときの、割り当ての初めの額",
)
def suggest_allocation(
    invoice_id: str,
    ctx: ReadContext,
    as_of: Annotated[date, Query(description="残高を見る日")],
    received_amount: Annotated[
        int, Query(ge=0, le=MAX_AMOUNT, description="まだ割り当てていない入金の額")
    ],
) -> SuggestedAllocation:
    return settlements.suggest_allocation(ctx, invoice_id, as_of=as_of, received=received_amount)


@router.patch("/invoices/{invoice_id}", operation_id="updateInvoice", summary="請求の変更")
def update_invoice(invoice_id: str, body: InvoicePatch, commands: CommandsDep) -> Invoice:
    return commands.write(lambda ctx: receivables.update_invoice(ctx, invoice_id, body))


@router.post(
    "/invoices/{invoice_id}/void",
    operation_id="voidInvoice",
    summary="請求の取り消し",
    response_model=Invoice,
)
def void_invoice(
    invoice_id: str,
    body: VoidInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: receivables.void_invoice(ctx, invoice_id, body),
        status=200,
        dry_run=dry_run,
    )


@router.get(
    "/transactions/{transaction_id}/settlement-suggestions",
    operation_id="suggestSettlements",
    summary="消込の候補",
)
def suggest(transaction_id: str, ctx: ReadContext) -> CandidateList:
    return settlements.suggest(ctx, transaction_id)


@router.get(
    "/settlements/receipts",
    operation_id="listSettlementReceipts",
    summary="請求への入金と思われる、未仕訳の入金",
)
def receipts(ctx: ReadContext) -> ReceiptList:
    return settlements.receipts(ctx)


@router.post(
    "/settlements",
    operation_id="createSettlement",
    summary="消込",
    status_code=201,
    response_model=SettlementResult,
)
def settle(
    body: SettlementInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: settlements.settle(ctx, body), dry_run=dry_run
    )


@router.post(
    "/settlements/{settlement_id}/void",
    operation_id="voidSettlement",
    summary="消込の取り消し",
    response_model=SettlementResult,
)
def void_settlement(
    settlement_id: str,
    body: VoidInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: settlements.void(ctx, settlement_id, body),
        status=200,
        dry_run=dry_run,
    )


@router.get(
    "/fiscal-years/{year}/withholdings",
    operation_id="listWithholdings",
    summary="源泉徴収税額の集計",
)
def withholdings(year: Year, ctx: ReadContext) -> WithholdingList:
    return receivables.withholdings(ctx, year)


@router.get(
    "/open-liabilities", operation_id="listOpenLiabilities", summary="支払いの残っている未払金など"
)
def open_liabilities(ctx: ReadContext, as_of: date | None = None) -> OpenLiabilityList:
    return OpenLiabilityList(items=liabilities.open_liabilities(ctx, until=as_of))
