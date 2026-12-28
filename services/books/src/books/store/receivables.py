"""請求と、請求への割り当て。"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from sqlalchemy import ColumnElement, Connection, and_, func, select

from books.store import journal, schema
from books.types.journal import EntryRef, gross_lines
from books.types.receivables import Allocated, Invoice, InvoiceFields, SalesLine

# どれも as_of は、残高を見る日。その日までの消込だけを引く


def find(connection: Connection, invoice_id: str) -> Invoice | None:
    """取り消した請求も返す。"""
    found = _load(connection, [schema.invoice.c.id == invoice_id], date.max)
    return found[0] if found else None


def accrued_until(
    connection: Connection, until: date, *, as_of: date, partner_id: str | None = None
) -> list[Invoice]:
    """until までに発生した請求。取り消した請求を除く。古い順。"""
    v = schema.invoice
    where: list[ColumnElement[bool]] = [
        v.c.voided_at.is_(None),
        v.c.accrual_date <= until.isoformat(),
    ]
    if partner_id:
        where.append(v.c.partner_id == partner_id)
    return _load(connection, where, as_of)


def accrued_in(connection: Connection, year: int, *, as_of: date) -> list[Invoice]:
    """year に発生した請求。取り消した請求を除く。古い順。"""
    v = schema.invoice
    where = [v.c.voided_at.is_(None), v.c.accrual_date.between(f"{year}-01-01", f"{year}-12-31")]
    return _load(connection, where, as_of)


def _load(
    connection: Connection, where: Sequence[ColumnElement[bool]], as_of: date
) -> list[Invoice]:
    v, p = schema.invoice, schema.partner
    rows = connection.execute(
        select(v, p.c.name.label("partner_name"))
        .join(p, p.c.id == v.c.partner_id)
        .where(*where)
        .order_by(v.c.accrual_date, v.c.invoice_no, v.c.id)
    ).all()
    allocated = _allocations(connection, [r.id for r in rows], as_of)
    ids = [r.journal_entry_id for r in rows if r.journal_entry_id]
    entries = {e.id: e for e in journal.load(connection, ids)}
    sales = {
        entry_id: [
            SalesLine(
                account_code=line.account_code,
                amount=line.amount,
                tax_category_code=line.tax_category_code,
            )
            for line in gross_lines(entry)
            if line.side == "CREDIT"
        ]
        for entry_id, entry in entries.items()
    }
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
                sales_lines=sales.get(r.journal_entry_id, []),
                allocations=found,
                entry=EntryRef(id=entry.id, entry_no=entry.entry_no) if entry else None,
                documents=entry.documents if entry else [],
                is_opening=entry is None,
                has_withholding_difference=balance == 0 and withheld != r.withholding_amount,
                voided_at=r.voided_at,
            )
        )
    return result


def _reduced(a: Allocated) -> int:
    return a.cash_amount + a.withholding_amount + a.fee_amount + a.bad_debt_amount


def _allocations(
    connection: Connection, ids: Sequence[str], as_of: date
) -> dict[str, list[Allocated]]:
    a, s, e = schema.settlement_allocation, schema.settlement, schema.journal_entry
    found: dict[str, list[Allocated]] = defaultdict(list)
    for r in connection.execute(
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
                entry=EntryRef(id=r.journal_entry_id, entry_no=r.entry_no),
                cash_amount=r.cash_amount,
                withholding_amount=r.withholding_amount,
                fee_amount=r.fee_amount,
                bad_debt_amount=r.bad_debt_amount,
            )
        )
    return found


def is_number_used(
    connection: Connection, partner_id: str, invoice_no: str, except_id: str | None = None
) -> bool:
    """同じ取引先に、同じ番号の請求があるか。取り消した請求を除く。"""
    v = schema.invoice
    found = select(v.c.id).where(
        v.c.partner_id == partner_id,
        v.c.invoice_no == invoice_no,
        v.c.voided_at.is_(None),
        v.c.id != (except_id or ""),
    )
    return connection.execute(found).first() is not None


def columns(data: InvoiceFields) -> dict[str, Any]:
    names = {"partner_id", "invoice_no", "accrual_date", "total_amount", "withholding_amount"}
    return data.model_dump(mode="json", include=names)


def insert(
    connection: Connection,
    invoice_id: str,
    data: InvoiceFields,
    *,
    entry_id: str | None,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.invoice.insert().values(
            id=invoice_id,
            **columns(data),
            journal_entry_id=entry_id,
            created_at=created_at,
            actor=actor,
        )
    )


def update(connection: Connection, invoice_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """変える前の、同じ列の値を返す。"""
    v = schema.invoice
    row = connection.execute(select(v).where(v.c.id == invoice_id)).one()
    connection.execute(v.update().where(v.c.id == invoice_id).values(**values))
    return {n: row._mapping[n] for n in values}


def void(connection: Connection, invoice_id: str, *, voided_at: str, reason: str) -> None:
    v = schema.invoice
    connection.execute(
        v.update().where(v.c.id == invoice_id).values(voided_at=voided_at, void_reason=reason)
    )


def direct_withholdings(
    connection: Connection, year: int, withholding_account: str
) -> list[tuple[str, int, int]]:
    """請求を使わずに計上した源泉徴収の、取引先、収入、税額。

    期首残高の仕訳、消込の仕訳、反対仕訳と、打ち消した仕訳を除く。
    """
    x, a, s, r = (
        schema.posted_line,
        schema.account,
        schema.settlement,
        schema.journal_entry.alias(),
    )
    rows = connection.execute(
        select(x.c.entry_id, x.c.partner_id, func.sum(x.c.signed_amount).label("amount"))
        .outerjoin(s, s.c.journal_entry_id == x.c.entry_id)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            x.c.account_code == withholding_account,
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
        for row in connection.execute(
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
