"""消費税の計算に入れる、仕訳の行。"""

from datetime import date

from books.domain import consumption_tax as tax
from books.store import tax_lines as store
from books.usecase.context import Context
from books.usecase.tax_periods import covers, taxable_periods

_NATURAL = {
    "SALE": "CREDIT",
    "SALE_RETURN": "DEBIT",
    "PURCHASE": "DEBIT",
    "PURCHASE_RETURN": "CREDIT",
    "BAD_DEBT": "DEBIT",
    "BAD_DEBT_RECOVERY": "CREDIT",
}


def tax_lines(
    ctx: Context, start: date, end: date, category: str | None
) -> tuple[tax.TaxLine, ...]:
    """税区分の付いた仕訳行。category は、行に事業区分が無いときに使う。"""
    credited = _credited_bad_debts(ctx)
    found = []
    for r in store.between(ctx.connection, start, end):
        is_sale = r.tax_side in ("SALE", "SALE_RETURN") and r.treatment == "TAXABLE"
        chosen = (r.simplified_category or category) if is_sale else None
        found.append(
            tax.TaxLine(
                side=r.tax_side,
                treatment=r.treatment,
                entry_date=r.entry_date,
                tax_date=r.tax_date,
                gross=r.gross_amount if r.side == _NATURAL[r.tax_side] else -r.gross_amount,
                rate_kind=r.rate_kind,
                invoice_status=r.invoice_status,
                simplified_category=int(chosen.removeprefix("TYPE_")) if chosen else None,
                was_credited=r.settles_line_id is None or r.settles_line_id in credited,
                partner_key=r.partner_id,
            )
        )
    return tuple(found)


def _credited_bad_debts(ctx: Context) -> set[str]:
    """税額を控除した貸倒れの行。回収したときに、売上税額に足す。"""
    periods = taxable_periods(ctx)
    return {
        line_id
        for line_id, *days in store.bad_debts(ctx.connection)
        if all(covers(periods, day) for day in days)
    }
