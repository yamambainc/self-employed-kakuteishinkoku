"""未決済の負債。"""

from collections.abc import Iterable, Sequence
from datetime import date

from sqlalchemy import Connection, func, select

from books.domain.statement import Nature
from books.store import schema
from books.types.liabilities import OpenLiability

# 支払いで減らす負債の行。前受金は売上に、貸倒引当金は戻し入れに振り替えるので、除く
PAYABLE_LINES = (
    "NOTES_PAYABLE",
    "ACCOUNTS_PAYABLE",
    "BORROWINGS",
    "ACCRUED_LIABILITIES",
    "DEPOSITS_RECEIVED",
)


def open_liabilities(
    connection: Connection, *, line_ids: Iterable[str] | None = None, until: date | None = None
) -> list[OpenLiability]:
    """残りのある計上を、古い順に返す。

    期首残高の仕訳と、決算の仕訳の計上も数える。反対仕訳と、打ち消した仕訳、取込元の口座やカードの行を除く。
    """
    x, a, p = schema.posted_line, schema.account, schema.partner
    i, r = schema.import_source, schema.journal_entry.alias()
    ledger_accounts = select(i.c.ledger_account_code).where(i.c.nature == Nature.LEDGER)
    query = (
        select(x, a.c.name.label("account_name"), p.c.name.label("partner_name"))
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(p, p.c.id == x.c.partner_id)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.side == "CREDIT",
            x.c.kind != "REVERSAL",
            r.c.id.is_(None),
            (a.c.report_line.in_(PAYABLE_LINES)) | (a.c.system_role == "TAX_PAYABLE"),
            a.c.code.not_in(ledger_accounts),
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    )
    if line_ids is not None:
        query = query.where(x.c.id.in_(list(line_ids)))
    if until:
        query = query.where(x.c.entry_date <= until.isoformat())
    rows = connection.execute(query).all()
    paid = _paid(connection, [row.id for row in rows])
    return [
        OpenLiability(
            line_id=row.id,
            entry_id=row.entry_id,
            entry_no=row.entry_no,
            entry_date=row.entry_date,
            description=row.description,
            account_code=row.account_code,
            account_name=row.account_name,
            partner_id=row.partner_id,
            partner_name=row.partner_name,
            amount=row.amount,
            remaining_amount=row.amount - paid.get(row.id, 0),
        )
        for row in rows
        if paid.get(row.id, 0) < row.amount
    ]


def _paid(connection: Connection, line_ids: Sequence[str]) -> dict[str, int]:
    """計上の行ごとの、有効な支払いの合計。"""
    x, r = schema.posted_line, schema.journal_entry.alias()
    return {
        row[0]: row[1]
        for row in connection.execute(
            select(x.c.settles_line_id, func.sum(x.c.amount))
            .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
            .where(x.c.settles_line_id.in_(line_ids), r.c.id.is_(None))
            .group_by(x.c.settles_line_id)
        )
    }
