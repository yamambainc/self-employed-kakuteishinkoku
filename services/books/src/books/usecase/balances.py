"""科目ごとの残高と、期間の動き。

金額は、借方を正、貸方を負とする。
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date

from books.store import accounts as stored_accounts
from books.store import balances as store
from books.store import years
from books.types.balances import AccountInfo, Movement
from books.usecase.context import Context

Balances = Mapping[str, int]


def load_accounts(ctx: Context) -> dict[str, AccountInfo]:
    """並び順どおりの科目。"""
    return {x.code: x for x in store.accounts(ctx.connection)}


def openings(ctx: Context) -> dict[int, dict[str, int]]:
    """年分ごとの期首残高。

    最初の年分では、開始仕訳の残高とする。次の年分からは、前の年分の仕訳から計算する。
    """
    current, totals = store.yearly_totals(ctx.connection)
    accounts = store.accounts(ctx.connection)
    kept = {x.code for x in accounts if x.category in ("ASSET", "LIABILITY")}
    capital = stored_accounts.by_role(ctx.connection, "CAPITAL").code
    found: dict[int, dict[str, int]] = {}
    for year in years.numbers(ctx.connection):
        found[year] = _without_zero(current)
        current = carry_forward(add(current, totals.get(year, {})), kept, capital)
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
    return store.movements(ctx.connection, start, end, include_adjustments=include_adjustments)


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
