"""消費税の計算に入れる、仕訳の行。"""

from datetime import date

from sqlalchemy import select

from books.domain import consumption_tax as tax
from books.store import schema
from books.usecase.context import Context
from books.usecase.tax_periods import taxable_periods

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
    x, t = schema.posted_line, schema.tax_category
    credited = _credited_bad_debts(ctx)
    found = []
    for r in ctx.connection.execute(
        select(x, t.c.side.label("tax_side"), t.c.treatment, t.c.rate_kind)
        .join(t, t.c.code == x.c.tax_category_code)
        .where(
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            t.c.treatment != "OUT_OF_SCOPE",
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ):
        is_sale = r.tax_side in ("SALE", "SALE_RETURN") and r.treatment == "TAXABLE"
        chosen = (r.simplified_category or category) if is_sale else None
        found.append(
            tax.TaxLine(
                side=r.tax_side,
                treatment=r.treatment,
                entry_date=date.fromisoformat(r.entry_date),
                tax_date=date.fromisoformat(r.tax_date),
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
    x, t = schema.posted_line, schema.tax_category
    periods = taxable_periods(ctx)
    return {
        r.id
        for r in ctx.connection.execute(
            select(x.c.id, x.c.entry_date, x.c.tax_date)
            .join(t, t.c.code == x.c.tax_category_code)
            .where(t.c.side == "BAD_DEBT", t.c.treatment == "TAXABLE")
        )
        if all(
            any(p.covers(date.fromisoformat(d)) for p in periods)
            for d in (r.entry_date, r.tax_date)
        )
    }
