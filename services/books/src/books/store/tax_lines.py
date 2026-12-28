"""消費税の計算と確認に使う、税区分の付いた仕訳の行。"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlalchemy import Connection, Row, Select, func, select

from books.domain.consumption_tax.model import RateKind, Treatment
from books.domain.consumption_tax.model import Side as TaxSide
from books.store import schema
from books.types.journal import AdjustmentType, InvoiceStatus, Side


@dataclass(frozen=True)
class StoredTaxLine:
    """gross_amount は、税抜経理で分けた消費税を足した、税込の額。"""

    entry_id: str
    side: Side
    tax_side: TaxSide
    treatment: Treatment
    rate_kind: RateKind | None
    entry_date: date
    tax_date: date
    amount: int
    gross_amount: int
    tax_amount: int | None
    invoice_status: InvoiceStatus | None
    simplified_category: str | None
    # 回収した貸倒れなど、この行が対応する行
    settles_line_id: str | None
    partner_id: str | None


def _query() -> Select[Any]:
    x, t = schema.posted_line, schema.tax_category
    return select(
        x.c.entry_id,
        x.c.side,
        t.c.side.label("tax_side"),
        t.c.treatment,
        t.c.rate_kind,
        x.c.entry_date,
        x.c.tax_date,
        x.c.amount,
        x.c.gross_amount,
        x.c.tax_amount,
        x.c.invoice_status,
        x.c.simplified_category,
        x.c.settles_line_id,
        x.c.partner_id,
    ).join(t, t.c.code == x.c.tax_category_code)


def _line(row: Row[Any]) -> StoredTaxLine:
    return StoredTaxLine(
        entry_id=row.entry_id,
        side=row.side,
        tax_side=row.tax_side,
        treatment=row.treatment,
        rate_kind=row.rate_kind,
        entry_date=date.fromisoformat(row.entry_date),
        tax_date=date.fromisoformat(row.tax_date),
        amount=row.amount,
        gross_amount=row.gross_amount,
        tax_amount=row.tax_amount,
        invoice_status=row.invoice_status,
        simplified_category=row.simplified_category,
        settles_line_id=row.settles_line_id,
        partner_id=row.partner_id,
    )


def between(connection: Connection, start: date, end: date) -> list[StoredTaxLine]:
    """start から end までの行。日付と番号の順。対象外の税区分を除き、反対仕訳を含む。"""
    x, t = schema.posted_line, schema.tax_category
    rows = connection.execute(
        _query()
        .where(
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            t.c.treatment != "OUT_OF_SCOPE",
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    )
    return [_line(r) for r in rows]


def taxable_in(connection: Connection, year: int) -> list[StoredTaxLine]:
    """year の、課税の行。開始仕訳、反対仕訳、打ち消した仕訳を除く。"""
    x, t, undone = schema.posted_line, schema.tax_category, schema.journal_entry.alias()
    rows = connection.execute(
        _query()
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            x.c.kind.in_(("NORMAL", "ADJUSTMENT")),
            undone.c.id.is_(None),
            t.c.treatment == "TAXABLE",
        )
    )
    return [_line(r) for r in rows]


def bad_debts(connection: Connection) -> list[tuple[str, date, date]]:
    """課税売上げの貸倒れの行の、ID、仕訳の日付、もとの売上げの日。

    反対仕訳と、打ち消した仕訳の行も返す。
    """
    x, t = schema.posted_line, schema.tax_category
    rows = connection.execute(
        select(x.c.id, x.c.entry_date, x.c.tax_date)
        .join(t, t.c.code == x.c.tax_category_code)
        .where(t.c.side == "BAD_DEBT", t.c.treatment == "TAXABLE")
    )
    return [(r.id, date.fromisoformat(r.entry_date), date.fromisoformat(r.tax_date)) for r in rows]


def total_without(
    connection: Connection, year: int, account_code: str, kind: AdjustmentType
) -> int:
    """year の、科目の動きの合計。借方を正とする。kind の決算の仕訳と、その反対仕訳を除く。"""
    x, e = schema.posted_line, schema.journal_entry
    original = e.alias()
    is_kind = func.coalesce(original.c.adjustment_type, e.c.adjustment_type).is_(kind)
    total = connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0))
        .join(e, e.c.id == x.c.entry_id)
        .outerjoin(original, original.c.id == e.c.reverses_entry_id)
        .where(x.c.year == year, x.c.account_code == account_code, ~func.coalesce(is_kind, 0))
    ).scalar_one()
    return int(total)


def separated_tax(
    connection: Connection, entry_ids: Collection[str], side: Literal["SALE", "PURCHASE"]
) -> int:
    """entry_ids の仕訳で、side の行から税抜経理で分けた消費税の合計。"""
    x, t = schema.posted_line, schema.tax_category
    total = connection.execute(
        select(func.coalesce(func.sum(x.c.gross_amount - x.c.amount), 0))
        .join(t, t.c.code == x.c.tax_category_code)
        .where(x.c.entry_id.in_(entry_ids), t.c.side == side)
    ).scalar_one()
    return int(total)
