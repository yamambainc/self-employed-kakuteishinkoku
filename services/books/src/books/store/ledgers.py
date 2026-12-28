"""総勘定元帳と売掛帳の行。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, func, select

from books.store import schema
from books.types.journal import EntryKind, Side


@dataclass(frozen=True)
class LedgerLine:
    """1 つの科目の、登録した仕訳の行。signed_amount は、借方を正とする。"""

    entry_id: str
    entry_no: int
    entry_date: str
    kind: EntryKind
    description: str
    partner_id: str | None
    partner_name: str | None
    side: Side
    amount: int
    signed_amount: int
    posted_at: str
    reverses_entry_id: str | None
    reverses_entry_no: int | None


def lines(connection: Connection, account_code: str, start: date, end: date) -> list[LedgerLine]:
    """日付と番号の順。開始仕訳を除く。"""
    x, p, r = schema.posted_line, schema.partner, schema.journal_entry.alias()
    return [
        LedgerLine(**row._mapping)
        for row in connection.execute(
            select(
                x.c.entry_id,
                x.c.entry_no,
                x.c.entry_date,
                x.c.kind,
                x.c.description,
                x.c.partner_id,
                p.c.name.label("partner_name"),
                x.c.side,
                x.c.amount,
                x.c.signed_amount,
                x.c.posted_at,
                x.c.reverses_entry_id,
                r.c.entry_no.label("reverses_entry_no"),
            )
            .outerjoin(p, p.c.id == x.c.partner_id)
            .outerjoin(r, r.c.id == x.c.reverses_entry_id)
            .where(
                x.c.account_code == account_code,
                x.c.entry_date >= start.isoformat(),
                x.c.entry_date <= end.isoformat(),
                x.c.base_kind != "OPENING",
            )
            .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
        )
    ]


def account_names(
    connection: Connection, account_code: str, start: date, end: date
) -> dict[tuple[str, Side], list[str]]:
    """account_code を使った仕訳の、仕訳と貸借ごとの科目の名前。行の順で、重なりを除く。"""
    x, other, a = schema.posted_line, schema.posted_line.alias(), schema.account
    found: dict[tuple[str, Side], list[str]] = defaultdict(list)
    for entry_id, side, name in connection.execute(
        select(other.c.entry_id, other.c.side, a.c.name)
        .join(a, a.c.code == other.c.account_code)
        .where(
            other.c.entry_id.in_(
                select(x.c.entry_id).where(
                    x.c.account_code == account_code,
                    x.c.entry_date >= start.isoformat(),
                    x.c.entry_date <= end.isoformat(),
                )
            )
        )
        .order_by(other.c.entry_id, other.c.line_no)
    ):
        names = found[entry_id, side]
        if name not in names:
            names.append(name)
    return found


# 売掛帳


def unposted_invoices(connection: Connection) -> dict[str, int]:
    """帳簿の開始日より前から残る、仕訳の無い請求の、取引先ごとの合計。取り消した請求を除く。"""
    v = schema.invoice
    rows = connection.execute(
        select(v.c.partner_id, func.sum(v.c.total_amount))
        .where(v.c.journal_entry_id.is_(None), v.c.voided_at.is_(None))
        .group_by(v.c.partner_id)
    )
    return {row[0]: row[1] for row in rows}


def invoice_entries(connection: Connection) -> list[tuple[str, str, str | None]]:
    """請求を計上した仕訳の ID と、取引先の ID、請求の番号。取り消した請求も返す。"""
    v = schema.invoice
    rows = connection.execute(
        select(v.c.journal_entry_id, v.c.partner_id, v.c.invoice_no).where(
            v.c.journal_entry_id.is_not(None)
        )
    )
    return [(entry_id, partner_id, number) for entry_id, partner_id, number in rows]


def settlement_entries(connection: Connection) -> list[tuple[str, str, str | None]]:
    """消し込んだ仕訳の ID と、取引先の ID、請求の番号。古い請求の順。取り消した消込も返す。"""
    s, a, v = schema.settlement, schema.settlement_allocation, schema.invoice
    rows = connection.execute(
        select(s.c.journal_entry_id, v.c.partner_id, v.c.invoice_no)
        .join(a, a.c.settlement_id == s.c.id)
        .join(v, v.c.id == a.c.invoice_id)
        .order_by(v.c.accrual_date, v.c.id)
    )
    return [(entry_id, partner_id, number) for entry_id, partner_id, number in rows]
