"""請求の登録と変更、残高、源泉徴収税額の集計。"""

from collections import defaultdict
from datetime import date
from typing import Any

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, errors_under, not_found, unprocessable

from books.store import partners
from books.store import receivables as store
from books.types.journal import EntryContent, LineInput
from books.types.receivables import (
    Invoice,
    InvoiceFields,
    InvoiceInput,
    InvoiceList,
    InvoicePatch,
    Withholding,
    WithholdingList,
)
from books.types.values import VoidInput
from books.usecase import accounts, balances, journal
from books.usecase.context import Context
from books.usecase.years import first_book_day, get_year, year_closed

# 参照


def list_invoices(
    ctx: Context, as_of: date, *, partner_id: str | None = None, open_only: bool = False
) -> InvoiceList:
    items = store.accrued_until(ctx.connection, as_of, as_of=as_of, partner_id=partner_id)
    if open_only:
        items = [x for x in items if x.balance_amount]
    receivable = accounts.role_account(ctx, "RECEIVABLE").code
    opening = balances.openings(ctx).get(as_of.year)
    return InvoiceList(
        as_of=as_of,
        items=items,
        total_balance=sum(x.balance_amount for x in items),
        ledger_balance=(
            0 if opening is None else balances.at(ctx, as_of, opening).get(receivable, 0)
        ),
    )


def get_invoice(ctx: Context, invoice_id: str) -> Invoice:
    found = store.find(ctx.connection, invoice_id)
    if found is None:
        raise not_found("請求")
    return found


def open_invoices(ctx: Context, until: date) -> list[Invoice]:
    """until までに発生し、今も残高のある請求。古い順に並べる。"""
    found = store.accrued_until(ctx.connection, until, as_of=date.max)
    return [x for x in found if x.balance_amount]


# 登録と変更


def create_invoice(ctx: Context, data: InvoiceInput) -> Invoice:
    _check(ctx, data)
    invoice_id = new_id()
    entry_id = _post(ctx, data, data.document_ids)
    store.insert(
        ctx.connection,
        invoice_id,
        data,
        entry_id=entry_id,
        created_at=now_utc(),
        actor=ctx.actor,
    )
    return get_invoice(ctx, invoice_id)


def _check(ctx: Context, data: InvoiceFields, invoice_id: str | None = None) -> None:
    if data.withholding_amount > data.total_amount:
        raise unprocessable(
            "invalid_invoice",
            "源泉徴収の見込みの額が、請求の額より大きくなっています",
            [("/withholding_amount", "請求の額以下にしてください")],
        )
    for i, line in enumerate(data.sales_lines):
        account = accounts.check_account_code(
            ctx, line.account_code, f"/sales_lines/{i}/account_code"
        )
        if account.category != "REVENUE":
            raise unprocessable(
                "invalid_invoice",
                "売上の科目を確かめてください",
                [(f"/sales_lines/{i}/account_code", "売上などの、収益の科目を選んでください")],
            )
    if data.invoice_no and store.is_number_used(
        ctx.connection, data.partner_id, data.invoice_no, invoice_id
    ):
        raise conflict("invoice_no_in_use", "この取引先に、同じ番号の請求があります")
    if _is_opening(ctx, data.accrual_date):
        if data.sales_lines:
            raise unprocessable(
                "sales_before_book_start",
                "帳簿の開始日より前の請求では、売上を計上しません",
                [("/sales_lines", "空にしてください")],
            )
        _check_partner(ctx, data.partner_id)
    elif sum(x.amount for x in data.sales_lines) != data.total_amount:
        raise unprocessable(
            "sales_amount_mismatch",
            "売上の合計が、請求の額と一致しません",
            [("/sales_lines", f"合計を {data.total_amount:,} 円にしてください")],
        )


def _check_partner(ctx: Context, partner_id: str) -> None:
    if not partners.known_ids(ctx.connection, [partner_id]):
        raise unprocessable(
            "unknown_partner",
            "登録していない取引先です",
            [("/partner_id", "取引先を選んでください")],
        )


def _is_opening(ctx: Context, accrual_date: date) -> bool:
    return accrual_date < first_book_day(ctx)


def _post(
    ctx: Context,
    data: InvoiceFields,
    document_ids: list[str],
    corrects: str | None = None,
) -> str | None:
    """売掛金と売上の仕訳を作る。帳簿の開始日より前の請求では作らない。"""
    if _is_opening(ctx, data.accrual_date):
        year = get_year(ctx, first_book_day(ctx).year)
        if year.state == "CLOSED":
            raise year_closed(year.year)
        return None
    receivable = accounts.role_account(ctx, "RECEIVABLE").code
    content = EntryContent(
        entry_date=data.accrual_date,
        description=data.description or _title(ctx, data),
        document_ids=document_ids,
        lines=[
            LineInput(
                side="DEBIT",
                account_code=receivable,
                amount=data.total_amount,
                partner_id=data.partner_id,
            ),
            *(
                LineInput(side="CREDIT", partner_id=data.partner_id, **x.model_dump())
                for x in data.sales_lines
            ),
        ],
    )
    with errors_under("/entry"):
        return journal.post(
            ctx,
            content,
            kind="NORMAL",
            corrects=corrects,
            reason="請求の変更" if corrects else None,
        )


def _title(ctx: Context, data: InvoiceFields) -> str:
    _check_partner(ctx, data.partner_id)
    name = partners.names(ctx.connection, [data.partner_id])[data.partner_id]
    return f"{name} 請求 {data.invoice_no or ''}".strip()


def update_invoice(ctx: Context, invoice_id: str, patch: InvoicePatch) -> Invoice:
    before = _editable(ctx, invoice_id)
    changed = patch.model_fields_set
    empty = [n for n in changed - {"invoice_no"} if getattr(patch, n) is None]
    if empty:
        raise unprocessable(
            "invalid_invoice", "空にできない項目です", [(f"/{n}", "必須です") for n in empty]
        )
    values: dict[str, Any] = {
        n: getattr(before, n) for n in InvoiceFields.model_fields if n != "sales_lines"
    }
    values["sales_lines"] = before.sales_lines
    values |= {n: getattr(patch, n) for n in changed}
    data = InvoiceFields(**values)
    _check(ctx, data, invoice_id)

    accounted = {"partner_id", "accrual_date", "total_amount", "description", "sales_lines"}
    is_accounted = any(getattr(data, n) != getattr(before, n) for n in changed & accounted)
    update: dict[str, Any] = store.columns(data)
    if is_accounted:
        if before.allocations:
            raise _has_settlements()
        documents = [d.id for d in before.documents]
        if before.entry:
            journal.reverse(ctx, before.entry.id, "請求の変更")
        update["journal_entry_id"] = _post(
            ctx, data, documents, corrects=before.entry.id if before.entry else None
        )
    elif data.withholding_amount != before.withholding_amount and not before.is_opening:
        year = get_year(ctx, before.accrual_date.year)
        if year.state == "CLOSED":
            raise year_closed(year.year)
    old = store.update(ctx.connection, invoice_id, update)
    ctx.audit("invoice", invoice_id, "UPDATE", old, update)
    return get_invoice(ctx, invoice_id)


def void_invoice(ctx: Context, invoice_id: str, data: VoidInput) -> Invoice:
    before = _editable(ctx, invoice_id)
    if before.allocations:
        raise _has_settlements()
    if before.entry:
        journal.reverse(ctx, before.entry.id, data.reason)
    else:
        year = get_year(ctx, first_book_day(ctx).year)
        if year.state == "CLOSED":
            raise year_closed(year.year)
    values = {"voided_at": now_utc(), "void_reason": data.reason}
    store.void(ctx.connection, invoice_id, voided_at=values["voided_at"], reason=data.reason)
    ctx.audit("invoice", invoice_id, "VOID", None, values)
    return get_invoice(ctx, invoice_id)


def _editable(ctx: Context, invoice_id: str) -> Invoice:
    found = get_invoice(ctx, invoice_id)
    if found.voided_at:
        raise conflict("invoice_voided", "取り消した請求です")
    return found


def _has_settlements() -> Exception:
    return conflict("has_settlements", "この請求には消込があります。先に、消込を取り消してください")


# 源泉徴収税額


def withholdings(ctx: Context, year: int) -> WithholdingList:
    """発生日がその年分の請求と、その年分の仕訳で直接計上した額を、支払者ごとに合計する。"""
    get_year(ctx, year)
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for x in store.accrued_in(ctx.connection, year, as_of=date.max):
        if x.is_opening:
            continue
        settled = sum(a.withholding_amount for a in x.allocations)
        rest = expected_withholding(x)
        if settled + rest:
            total = totals[x.partner_id]
            total[0] += x.total_amount
            total[1] += settled + rest
            total[2] += rest
    account = accounts.role_account(ctx, "OWNER_DRAW_WITHHOLDING").code
    for partner_id, revenue, withheld in store.direct_withholdings(ctx.connection, year, account):
        totals[partner_id][0] += revenue
        totals[partner_id][1] += withheld
    names = partners.names(ctx.connection, totals)
    items = [
        Withholding(
            partner_id=partner_id,
            partner_name=name,
            revenue_amount=totals[partner_id][0],
            withheld_amount=totals[partner_id][1],
            unreceived_amount=totals[partner_id][2],
        )
        for partner_id, name in names.items()
    ]
    return WithholdingList(
        items=items,
        withheld_total=sum(x.withheld_amount for x in items),
        unreceived_total=sum(x.unreceived_amount for x in items),
    )


def expected_withholding(invoice: Invoice) -> int:
    """見込みの源泉徴収の額のうち、まだ消し込んでいない額。残高より多くはならない。"""
    done = sum(a.withholding_amount for a in invoice.allocations)
    return min(invoice.balance_amount, max(0, invoice.withholding_amount - done))
