"""科目ごとの残高と、期間の動き。

金額は、借方を正、貸方を負とする。
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select

from books.domain.report_lines import Category
from books.store import schema
from books.usecase.context import Context

Balances = Mapping[str, int]


@dataclass(frozen=True)
class AccountInfo:
    code: str
    name: str
    category: Category
    report_line: str

    @property
    def sign(self) -> int:
        """残高が、ふつう借方に出る科目は 1、貸方に出る科目は -1。"""
        if self.report_line == "CLOSING_INVENTORY":
            return -1
        is_debit = self.category in ("ASSET", "EXPENSE") or self.report_line == "OWNER_DRAW"
        return 1 if is_debit else -1


@dataclass(frozen=True)
class Movement:
    """1 か月の、1 つの科目の動き。"""

    year: int
    month: int
    account: str
    is_adjustment: bool
    amount: int


def load_accounts(ctx: Context) -> dict[str, AccountInfo]:
    """並び順どおりの科目。"""
    a = schema.account
    query = select(a.c.code, a.c.name, a.c.category, a.c.report_line)
    return {
        r.code: AccountInfo(r.code, r.name, r.category, r.report_line)
        for r in ctx.connection.execute(query.order_by(a.c.sort_order, a.c.code))
    }


def openings(ctx: Context) -> dict[int, dict[str, int]]:
    """年分ごとの期首残高。

    最初の年分では、開始仕訳の残高とする。次の年分からは、前の年分の仕訳から計算する。
    """
    x = schema.posted_line
    is_opening = x.c.base_kind == "OPENING"
    totals: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    first: dict[str, int] = {}
    for r in ctx.connection.execute(
        select(x.c.year, x.c.account_code, is_opening, func.sum(x.c.signed_amount)).group_by(
            x.c.year, x.c.account_code, is_opening
        )
    ):
        year, account, opening, amount = r
        if opening:
            first[account] = amount
        else:
            totals[year][account] += amount
    y, a = schema.fiscal_year, schema.account
    years = ctx.connection.execute(select(y.c.year).order_by(y.c.year)).scalars().all()
    kept = set(
        ctx.connection.execute(
            select(a.c.code).where(a.c.category.in_(("ASSET", "LIABILITY")))
        ).scalars()
    )
    capital = ctx.connection.execute(
        select(a.c.code).where(a.c.system_role == "CAPITAL")
    ).scalar_one()
    found: dict[int, dict[str, int]] = {}
    current = first
    for year in years:
        found[year] = _without_zero(current)
        current = carry_forward(add(current, totals[year]), kept, capital)
    return found


def carry_forward(closing: Balances, kept: Iterable[str], capital: str) -> dict[str, int]:
    """資産と負債を残し、ほかは元入金にまとめる。

    元入金 + 所得 + 事業主借 - 事業主貸 は、貸方を負とした、資産と負債のほかの残高の合計になる。
    """
    names = set(kept)
    result = {code: amount for code, amount in closing.items() if code in names}
    result[capital] = sum(amount for code, amount in closing.items() if code not in names)
    return result


def movements(
    ctx: Context, start: date, end: date, *, include_adjustments: bool = True
) -> list[Movement]:
    """期間の動き。開始仕訳は期首残高に入れるので、除く。"""
    x = schema.posted_line
    month = func.substr(x.c.entry_date, 6, 2)
    is_adjustment = x.c.base_kind == "ADJUSTMENT"
    query = (
        select(
            x.c.year,
            month.label("month"),
            x.c.account_code,
            is_adjustment.label("is_adjustment"),
            func.sum(x.c.signed_amount).label("amount"),
        )
        .where(
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            x.c.base_kind != "OPENING",
        )
        .group_by(x.c.year, month, x.c.account_code, is_adjustment)
    )
    if not include_adjustments:
        query = query.where(~is_adjustment)
    return [
        Movement(r.year, int(r.month), r.account_code, bool(r.is_adjustment), r.amount)
        for r in ctx.connection.execute(query)
        if r.amount
    ]


def at(
    ctx: Context, day: date, opening: Balances, *, include_adjustments: bool = True
) -> dict[str, int]:
    """day の終わりの残高。opening は、その年分の期首残高。"""
    changes = movements(ctx, date(day.year, 1, 1), day, include_adjustments=include_adjustments)
    return _without_zero(add(opening, by_account(changes)))


def by_account(changes: Iterable[Movement]) -> dict[str, int]:
    result: dict[str, int] = defaultdict(int)
    for m in changes:
        result[m.account] += m.amount
    return result


def add(left: Balances, right: Balances) -> dict[str, int]:
    return {code: left.get(code, 0) + right.get(code, 0) for code in {*left, *right}}


def _without_zero(balances: Balances) -> dict[str, int]:
    return {code: amount for code, amount in balances.items() if amount}
