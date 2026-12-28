"""最初の年分の期首残高。"""

from datetime import date
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.problems import unprocessable
from sqlalchemy import exists, select

from books.store import schema
from books.types.journal import EntryContent, EntryRef, JournalEntry, LineInput
from books.types.values import MAX_AMOUNT
from books.usecase import journal, masters
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed

DEBIT_CATEGORIES = {"ASSET"}


class OpeningLine(Input):
    account_code: str
    # 資産は借方、負債は貸方の残高を正とする
    amount: int = Field(gt=0, le=MAX_AMOUNT)


class OpeningInput(Input):
    lines: list[OpeningLine] = Field(max_length=100)


class OpeningBalances(Output):
    book_start_date: date
    lines: list[OpeningLine]
    # 資産から負債を引いた元入金
    capital_amount: int
    entry: EntryRef | None


def get_opening(ctx: Context, year: int) -> OpeningBalances:
    fiscal_year = get_year(ctx, year)
    entry = _current(ctx, year)
    lines: list[OpeningLine] = []
    capital = 0
    if entry:
        role = masters.role_account(ctx, "CAPITAL").code
        for x in entry.lines:
            if x.account_code == role:
                capital += x.amount if x.side == "CREDIT" else -x.amount
            else:
                lines.append(OpeningLine(account_code=x.account_code, amount=x.amount))
    return OpeningBalances(
        book_start_date=fiscal_year.book_start_date,
        lines=lines,
        capital_amount=capital,
        entry=EntryRef(id=entry.id, entry_no=entry.entry_no) if entry else None,
    )


def put_opening(ctx: Context, year: int, data: OpeningInput) -> OpeningBalances:
    """開始仕訳を作り直す。前の開始仕訳は反対仕訳で打ち消す。"""
    fiscal_year = get_year(ctx, year)
    if not fiscal_year.is_first:
        raise unprocessable(
            "not_first_year",
            "期首残高を入力できるのは、最初の年分だけです。次の年分は前の年分から計算します",
        )
    if fiscal_year.state == "CLOSED":
        raise year_closed(year)
    lines = _lines(ctx, data)
    before = _current(ctx, year)
    if before:
        journal.reverse(ctx, before.id, "期首残高の入力し直し")
    if lines:
        journal.post(
            ctx,
            EntryContent(
                entry_date=fiscal_year.book_start_date, description="期首残高", lines=lines
            ),
            kind="OPENING",
            corrects=before.id if before else None,
            reason="期首残高の入力し直し" if before else None,
        )
    return get_opening(ctx, year)


def _lines(ctx: Context, data: OpeningInput) -> list[LineInput]:
    errors = []
    lines = []
    seen = set()
    net = 0
    for i, line in enumerate(data.lines):
        account = masters.check_account_code(ctx, line.account_code, f"/lines/{i}/account_code")
        if account.category not in ("ASSET", "LIABILITY"):
            errors.append((f"/lines/{i}/account_code", "資産か負債の科目を選んでください"))
        if line.account_code in seen:
            errors.append((f"/lines/{i}/account_code", "同じ科目が 2 回あります"))
        seen.add(line.account_code)
        side: Literal["DEBIT", "CREDIT"] = (
            "DEBIT" if account.category in DEBIT_CATEGORIES else "CREDIT"
        )
        net += line.amount if side == "DEBIT" else -line.amount
        lines.append(_line(side, line.account_code, line.amount))
    if errors:
        raise unprocessable("invalid_opening_balance", "期首残高の科目を確かめてください", errors)
    if net:
        capital = masters.role_account(ctx, "CAPITAL").code
        lines.append(_line("CREDIT" if net > 0 else "DEBIT", capital, abs(net)))
    return lines


def _line(side: Literal["DEBIT", "CREDIT"], account: str, amount: int) -> LineInput:
    return LineInput(side=side, account_code=account, amount=amount)


def _current(ctx: Context, year: int) -> JournalEntry | None:
    e = schema.journal_entry
    other = e.alias()
    found = ctx.connection.execute(
        select(e.c.id).where(
            e.c.year == year,
            e.c.kind == "OPENING",
            e.c.state == "POSTED",
            ~exists().where(other.c.reverses_entry_id == e.c.id),
        )
    ).scalar()
    return journal.get_entry(ctx, found) if found else None
