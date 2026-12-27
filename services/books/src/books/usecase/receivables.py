"""請求の登録と変更、残高、源泉徴収税額の集計。"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, errors_under, not_found, unprocessable
from sqlalchemy import ColumnElement, Row, and_, func, select

from books.store import schema
from books.usecase import balances, journal, masters
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT, VoidInput
from books.usecase.years import first_book_day, get_year, year_closed


class SalesLine(Input):
    account_code: str = "sales"
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    tax_category_code: str | None = None


class InvoiceFields(Input):
    partner_id: str
    invoice_no: str | None = Field(default=None, min_length=1, max_length=60)
    accrual_date: date = Field(strict=False)
    total_amount: int = Field(gt=0, le=MAX_AMOUNT)
    withholding_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    description: str = Field(default="", max_length=200)
    # 売上の行。帳簿の開始日より前の請求では、売上を計上しないので空にする
    sales_lines: list[SalesLine] = Field(default=[], max_length=20)


class InvoiceInput(InvoiceFields):
    document_ids: list[str] = Field(default=[], max_length=50)


class InvoicePatch(Input):
    """省いた項目は変えない。金額や発生日を変えると、売上の仕訳を訂正する。"""

    partner_id: str | None = None
    invoice_no: str | None = Field(default=None, min_length=1, max_length=60)
    accrual_date: date | None = Field(default=None, strict=False)
    total_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    withholding_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    description: str | None = Field(default=None, max_length=200)
    sales_lines: list[SalesLine] | None = Field(default=None, max_length=20)


class Allocated(Output):
    """1 つの請求への、1 回の割り当て。"""

    settlement_id: str
    settled_on: date
    entry: journal.EntryRef
    cash_amount: int
    withholding_amount: int
    fee_amount: int
    bad_debt_amount: int


class Invoice(Output):
    id: str
    partner_id: str
    partner_name: str
    invoice_no: str | None
    accrual_date: date
    total_amount: int
    # 源泉徴収される見込みの額
    withholding_amount: int
    # as_of の日の残高
    balance_amount: int
    description: str
    sales_lines: list[SalesLine]
    allocations: list[Allocated]
    entry: journal.EntryRef | None
    documents: list[journal.LinkedDocument]
    # 帳簿の開始日より前から残る請求
    is_opening: bool
    # 入金を終えた請求で、源泉徴収された額が見込みと違う
    has_withholding_difference: bool
    voided_at: str | None


class InvoiceList(Output):
    as_of: date
    items: list[Invoice]
    total_balance: int
    # 帳簿の売掛金の残高
    ledger_balance: int


class Withholding(Output):
    """支払者ごとの、源泉徴収の対象の収入と税額。"""

    partner_id: str
    partner_name: str
    revenue_amount: int
    withheld_amount: int
    # そのうち、まだ入金していない報酬に対応する額
    unreceived_amount: int


class WithholdingList(Output):
    items: list[Withholding]
    withheld_total: int
    unreceived_total: int


# 参照


def list_invoices(
    ctx: Context, as_of: date, *, partner_id: str | None = None, open_only: bool = False
) -> InvoiceList:
    v = schema.invoice
    where: list[ColumnElement[bool]] = [
        v.c.voided_at.is_(None),
        v.c.accrual_date <= as_of.isoformat(),
    ]
    if partner_id:
        where.append(v.c.partner_id == partner_id)
    items = _load(ctx, where, as_of)
    if open_only:
        items = [x for x in items if x.balance_amount]
    receivable = masters.role_account(ctx, "RECEIVABLE").code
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
    found = _load(ctx, [schema.invoice.c.id == invoice_id], date.max)
    if not found:
        raise not_found("請求")
    return found[0]


def open_invoices(ctx: Context, until: date) -> list[Invoice]:
    """until までに発生し、今も残高のある請求。古い順に並べる。"""
    v = schema.invoice
    where = [v.c.voided_at.is_(None), v.c.accrual_date <= until.isoformat()]
    return [x for x in _load(ctx, where, date.max) if x.balance_amount]


def _load(ctx: Context, where: Sequence[ColumnElement[bool]], as_of: date) -> list[Invoice]:
    v, p, x = schema.invoice, schema.partner, schema.journal_line
    c = ctx.connection
    rows = c.execute(
        select(v, p.c.name.label("partner_name"))
        .join(p, p.c.id == v.c.partner_id)
        .where(*where)
        .order_by(v.c.accrual_date, v.c.invoice_no, v.c.id)
    ).all()
    allocated = _allocations(ctx, [r.id for r in rows], as_of)
    ids = [r.journal_entry_id for r in rows if r.journal_entry_id]
    entries = {e.id: e for e in journal.load_entries(ctx, ids)}
    sales = defaultdict(list)
    for line in c.execute(
        select(x)
        .where(x.c.entry_id.in_(ids), x.c.side == "CREDIT")
        .order_by(x.c.entry_id, x.c.line_no)
    ):
        sales[line.entry_id].append(
            SalesLine(
                account_code=line.account_code,
                amount=line.amount,
                tax_category_code=line.tax_category_code,
            )
        )
    result = []
    for r in rows:
        found = allocated[r.id]
        entry = entries.get(r.journal_entry_id)
        balance = r.total_amount - sum(map(_reduced, found))
        withheld = sum(a.withholding_amount for a in found)
        result.append(
            Invoice(
                id=r.id,
                partner_id=r.partner_id,
                partner_name=r.partner_name,
                invoice_no=r.invoice_no,
                accrual_date=r.accrual_date,
                total_amount=r.total_amount,
                withholding_amount=r.withholding_amount,
                balance_amount=0 if r.voided_at else balance,
                description=entry.description if entry else "",
                sales_lines=sales[r.journal_entry_id],
                allocations=found,
                entry=journal.EntryRef(id=entry.id, entry_no=entry.entry_no) if entry else None,
                documents=entry.documents if entry else [],
                is_opening=entry is None,
                has_withholding_difference=balance == 0 and withheld != r.withholding_amount,
                voided_at=r.voided_at,
            )
        )
    return result


def _reduced(a: Allocated) -> int:
    return a.cash_amount + a.withholding_amount + a.fee_amount + a.bad_debt_amount


def _allocations(ctx: Context, ids: Sequence[str], as_of: date) -> dict[str, list[Allocated]]:
    a, s, e = schema.settlement_allocation, schema.settlement, schema.journal_entry
    found: dict[str, list[Allocated]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(a, s.c.settled_on, s.c.journal_entry_id, e.c.entry_no)
        .join(s, s.c.id == a.c.settlement_id)
        .join(e, e.c.id == s.c.journal_entry_id)
        .where(
            a.c.invoice_id.in_(ids),
            s.c.voided_at.is_(None),
            s.c.settled_on <= as_of.isoformat(),
        )
        .order_by(s.c.settled_on, s.c.id)
    ):
        found[r.invoice_id].append(
            Allocated(
                settlement_id=r.settlement_id,
                settled_on=r.settled_on,
                entry=journal.EntryRef(id=r.journal_entry_id, entry_no=r.entry_no),
                cash_amount=r.cash_amount,
                withholding_amount=r.withholding_amount,
                fee_amount=r.fee_amount,
                bad_debt_amount=r.bad_debt_amount,
            )
        )
    return found


# 登録と変更


def create_invoice(ctx: Context, data: InvoiceInput) -> Invoice:
    _check(ctx, data)
    invoice_id = new_id()
    entry_id = _post(ctx, data, data.document_ids)
    ctx.connection.execute(
        schema.invoice.insert().values(
            id=invoice_id,
            **_columns(data),
            journal_entry_id=entry_id,
            created_at=now_utc(),
            actor=ctx.actor,
        )
    )
    return get_invoice(ctx, invoice_id)


def _columns(data: InvoiceFields) -> dict[str, Any]:
    names = {"partner_id", "invoice_no", "accrual_date", "total_amount", "withholding_amount"}
    return data.model_dump(mode="json", include=names)


def _check(ctx: Context, data: InvoiceFields, invoice_id: str | None = None) -> None:
    if data.withholding_amount > data.total_amount:
        raise unprocessable(
            "invalid_invoice",
            "源泉徴収の見込みの額が、請求の額より大きくなっています",
            [("/withholding_amount", "請求の額以下にしてください")],
        )
    for i, line in enumerate(data.sales_lines):
        account = masters.check_account_code(
            ctx, line.account_code, f"/sales_lines/{i}/account_code"
        )
        if account.category != "REVENUE":
            raise unprocessable(
                "invalid_invoice",
                "売上の科目を確かめてください",
                [(f"/sales_lines/{i}/account_code", "売上などの、収益の科目を選んでください")],
            )
    v = schema.invoice
    if (
        data.invoice_no
        and ctx.connection.execute(
            select(v.c.id).where(
                v.c.partner_id == data.partner_id,
                v.c.invoice_no == data.invoice_no,
                v.c.voided_at.is_(None),
                v.c.id != (invoice_id or ""),
            )
        ).first()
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
    p = schema.partner
    if not ctx.connection.execute(select(p.c.id).where(p.c.id == partner_id)).first():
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
    receivable = masters.role_account(ctx, "RECEIVABLE").code
    content = journal.EntryContent(
        entry_date=data.accrual_date,
        description=data.description or _title(ctx, data),
        document_ids=document_ids,
        lines=[
            journal.LineInput(
                side="DEBIT",
                account_code=receivable,
                amount=data.total_amount,
                partner_id=data.partner_id,
            ),
            *(
                journal.LineInput(side="CREDIT", partner_id=data.partner_id, **x.model_dump())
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
    p = schema.partner
    name = ctx.connection.execute(select(p.c.name).where(p.c.id == data.partner_id)).scalar_one()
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
    v = schema.invoice
    update: dict[str, Any] = _columns(data)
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
    row = ctx.connection.execute(select(v).where(v.c.id == invoice_id)).one()
    ctx.connection.execute(v.update().where(v.c.id == invoice_id).values(**update))
    ctx.audit("invoice", invoice_id, "UPDATE", _changed(row, update), update)
    return get_invoice(ctx, invoice_id)


def _changed(row: Row[Any], update: dict[str, Any]) -> dict[str, Any]:
    return {n: row._mapping[n] for n in update}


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
    v = schema.invoice
    values = {"voided_at": now_utc(), "void_reason": data.reason}
    ctx.connection.execute(v.update().where(v.c.id == invoice_id).values(**values))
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
    v = schema.invoice
    for x in _load(
        ctx,
        [v.c.voided_at.is_(None), v.c.accrual_date.between(f"{year}-01-01", f"{year}-12-31")],
        date.max,
    ):
        if x.is_opening:
            continue
        settled = sum(a.withholding_amount for a in x.allocations)
        rest = expected_withholding(x)
        if settled + rest:
            total = totals[x.partner_id]
            total[0] += x.total_amount
            total[1] += settled + rest
            total[2] += rest
    for partner_id, revenue, withheld in _direct(ctx, year):
        totals[partner_id][0] += revenue
        totals[partner_id][1] += withheld
    p = schema.partner
    names = {
        r.id: r.name
        for r in ctx.connection.execute(
            select(p.c.id, p.c.name).where(p.c.id.in_(list(totals))).order_by(p.c.name, p.c.id)
        )
    }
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


def _direct(ctx: Context, year: int) -> list[tuple[str, int, int]]:
    """請求を使わずに計上した源泉徴収の、取引先、収入、税額。"""
    x, a, s, r = (
        schema.posted_line,
        schema.account,
        schema.settlement,
        schema.journal_entry.alias(),
    )
    withholding = masters.role_account(ctx, "OWNER_DRAW_WITHHOLDING").code
    rows = ctx.connection.execute(
        select(x.c.entry_id, x.c.partner_id, func.sum(x.c.signed_amount).label("amount"))
        .outerjoin(s, s.c.journal_entry_id == x.c.entry_id)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            x.c.account_code == withholding,
            x.c.base_kind != "OPENING",
            x.c.kind != "REVERSAL",
            r.c.id.is_(None),
            s.c.id.is_(None),
            x.c.partner_id.is_not(None),
        )
        .group_by(x.c.entry_id, x.c.partner_id)
    ).all()
    payers: dict[str, int] = defaultdict(int)
    for row in rows:
        payers[row.entry_id] += 1
    revenue: dict[tuple[str, str | None], int] = {
        (row.entry_id, row.partner_id): -row.amount
        for row in ctx.connection.execute(
            select(x.c.entry_id, x.c.partner_id, func.sum(x.c.signed_amount).label("amount"))
            .join(a, and_(a.c.code == x.c.account_code, a.c.category == "REVENUE"))
            .where(x.c.entry_id.in_(list(payers)))
            .group_by(x.c.entry_id, x.c.partner_id)
        )
    }
    return [
        (
            row.partner_id,
            revenue.get((row.entry_id, row.partner_id), 0)
            # 支払者が 1 人の仕訳では、取引先の無い売上の行も、その支払者の収入とする
            + (revenue.get((row.entry_id, None), 0) if payers[row.entry_id] == 1 else 0),
            row.amount,
        )
        for row in rows
    ]
