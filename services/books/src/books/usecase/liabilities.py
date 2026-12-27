"""未決済の負債。計上した仕訳行のうち、支払いがまだ済んでいない額。"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING

from service_platform.api import Output
from service_platform.problems import unprocessable
from sqlalchemy import ColumnElement, func, select

from books.store import schema
from books.usecase.context import Context

if TYPE_CHECKING:
    from books.usecase.journal import EntryContent

# 支払いで減らす負債の行。前受金は売上に、貸倒引当金は戻し入れに振り替えるので、除く
PAYABLE_LINES = (
    "NOTES_PAYABLE",
    "ACCOUNTS_PAYABLE",
    "BORROWINGS",
    "ACCRUED_LIABILITIES",
    "DEPOSITS_RECEIVED",
)


class OpenLiability(Output):
    """計上した仕訳行と、その残り。"""

    line_id: str
    entry_id: str
    entry_no: int
    entry_date: date
    description: str
    account_code: str
    account_name: str
    partner_id: str | None
    partner_name: str | None
    amount: int
    remaining_amount: int


class OpenLiabilityList(Output):
    items: list[OpenLiability]


def open_liabilities(
    ctx: Context, *conditions: ColumnElement[bool], until: date | None = None
) -> list[OpenLiability]:
    """残りのある計上を、古い順に返す。"""
    x, a, p = schema.posted_line, schema.account, schema.partner
    i, r = schema.import_source, schema.journal_entry.alias()
    ledger_accounts = select(i.c.ledger_account_code).where(i.c.nature == "LEDGER")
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
            *conditions,
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    )
    if until:
        query = query.where(x.c.entry_date <= until.isoformat())
    rows = ctx.connection.execute(query).all()
    paid = _paid(ctx, [row.id for row in rows])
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


def _paid(ctx: Context, line_ids: Sequence[str]) -> dict[str, int]:
    """計上の行ごとの、有効な支払いの合計。"""
    x, r = schema.posted_line, schema.journal_entry.alias()
    return {
        row[0]: row[1]
        for row in ctx.connection.execute(
            select(x.c.settles_line_id, func.sum(x.c.amount))
            .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
            .where(x.c.settles_line_id.in_(line_ids), r.c.id.is_(None))
            .group_by(x.c.settles_line_id)
        )
    }


def check(ctx: Context, data: EntryContent) -> None:
    """支払いの行が指す計上の行が、残りのある同じ科目の行であること。"""
    wanted: dict[str, int] = defaultdict(int)
    for line in data.lines:
        if line.settles_line_id:
            wanted[line.settles_line_id] += line.amount
    if not wanted:
        return
    found = {
        x.line_id: x
        for x in open_liabilities(
            ctx, schema.posted_line.c.id.in_(list(wanted)), until=data.entry_date
        )
    }
    errors = []
    for i, line in enumerate(data.lines):
        if line.settles_line_id is None:
            continue
        target = found.get(line.settles_line_id)
        if target is None or line.side != "DEBIT" or line.account_code != target.account_code:
            errors.append((f"/lines/{i}/settles_line_id", "支払いの残っている計上ではありません"))
        elif wanted[line.settles_line_id] > target.remaining_amount:
            errors.append(
                (f"/lines/{i}/amount", f"残りの {target.remaining_amount:,} 円までにしてください")
            )
    if errors:
        raise unprocessable(
            "invalid_settlement_line", "未払金などの支払いを確かめてください", errors
        )
