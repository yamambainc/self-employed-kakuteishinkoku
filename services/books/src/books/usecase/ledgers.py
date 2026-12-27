"""帳簿を、PDF と CSV に書き出す表にする。"""

from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Final, Literal

from service_platform.clock import JST
from service_platform.sheets import Cell, Column, Section, Sheet
from sqlalchemy import select

from books.store import schema
from books.usecase import journal, reports
from books.usecase.context import Context
from books.usecase.years import get_year

LedgerName = Literal["journal", "ledger"]

KINDS: Final[Mapping[str, str]] = {
    "OPENING": "期首残高",
    "NORMAL": "",
    "ADJUSTMENT": "決算",
    "REVERSAL": "反対仕訳",
}


def sheet(ctx: Context, year: int, name: LedgerName) -> Sheet:
    fiscal_year = get_year(ctx, year)
    title, columns, build, heading = _BOOKS[name]
    return Sheet(
        title=f"{year} 年分 {title}",
        columns=columns,
        sections=build(ctx, year),
        heading_title=heading,
        mark="確認用" if fiscal_year.state == "OPEN" else "",
    )


def file_name(ctx: Context, year: int, name: LedgerName, extension: str) -> str:
    mark = "_確認用" if get_year(ctx, year).state == "OPEN" else ""
    return f"{year}年分_{_BOOKS[name][0]}{mark}.{extension}"


def local_time(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(JST).strftime("%Y-%m-%d %H:%M")


def _journal(ctx: Context, year: int) -> list[Section]:
    e = schema.journal_entry
    ids = (
        ctx.connection.execute(
            select(e.c.id)
            .where(e.c.year == year, e.c.state == "POSTED")
            .order_by(e.c.entry_date, e.c.entry_no)
        )
        .scalars()
        .all()
    )
    rows: list[list[Cell]] = []
    for start in range(0, len(ids), 500):
        for entry in journal.load_entries(ctx, ids[start : start + 500]):
            for line in entry.lines:
                rows.append(
                    [
                        entry.entry_no,
                        entry.entry_date.isoformat(),
                        KINDS[entry.kind],
                        line.account_name,
                        line.amount if line.side == "DEBIT" else None,
                        line.amount if line.side == "CREDIT" else None,
                        line.tax_category_name,
                        line.tax_amount,
                        line.partner_name,
                        entry.description,
                        entry.reverses.entry_no if entry.reverses else None,
                        local_time(entry.posted_at),
                    ]
                )
    return [Section("", rows)]


def _ledger(ctx: Context, year: int) -> list[Section]:
    sections = []
    for book in reports.ledgers(ctx, year):
        rows: list[list[Cell]] = [
            [None, _first_day(ctx, year), "期首残高", *[None] * 4, book.opening_amount, None, None]
        ]
        for row in book.rows:
            rows.append(
                [
                    row.entry.entry_no,
                    row.entry_date.isoformat(),
                    "、".join(row.counter_accounts),
                    row.partner_name,
                    row.description,
                    row.amount if row.side == "DEBIT" else None,
                    row.amount if row.side == "CREDIT" else None,
                    row.balance_amount,
                    row.reverses_entry_no,
                    local_time(row.posted_at),
                ]
            )
        rows.append(
            [
                None,
                None,
                "合計",
                None,
                None,
                book.debit_total,
                book.credit_total,
                book.closing_amount,
                None,
                None,
            ]
        )
        sections.append(Section(book.account_name, rows))
    return sections


def _first_day(ctx: Context, year: int) -> str:
    start: date = get_year(ctx, year).book_start_date
    return start.isoformat()


_ENTRY = Column("仕訳番号", 6)
_DAY = Column("取引日", 9)
_REVERSES = Column("打ち消した仕訳", 6)
_POSTED = Column("入力日時", 12)

_BOOKS: Final[
    Mapping[str, tuple[str, tuple[Column, ...], Callable[[Context, int], list[Section]], str]]
] = {
    "journal": (
        "仕訳帳",
        (
            _ENTRY,
            _DAY,
            Column("種類", 7),
            Column("科目", 14),
            Column("借方", 10, is_amount=True),
            Column("貸方", 10, is_amount=True),
            Column("税区分", 12),
            Column("うち消費税", 8, is_amount=True),
            Column("取引先", 14),
            Column("摘要", 20),
            _REVERSES,
            _POSTED,
        ),
        _journal,
        "",
    ),
    "ledger": (
        "総勘定元帳",
        (
            _ENTRY,
            _DAY,
            Column("相手科目", 18),
            Column("取引先", 15),
            Column("摘要", 22),
            Column("借方", 10, is_amount=True),
            Column("貸方", 10, is_amount=True),
            Column("残高", 11, is_amount=True),
            _REVERSES,
            _POSTED,
        ),
        _ledger,
        "科目",
    ),
}
