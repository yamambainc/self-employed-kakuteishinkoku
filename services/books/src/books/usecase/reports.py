"""貸借対照表、損益計算書、資産推移、総勘定元帳。"""

from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from closing_contract import Category, destination
from service_platform.api import Output
from service_platform.problems import not_found, unprocessable
from sqlalchemy import select

from books.domain import income_statement
from books.store import schema
from books.types.journal import EntryKind, EntryRef
from books.types.years import FiscalYear, ReturnType
from books.usecase import balances, journal
from books.usecase.balances import AccountInfo
from books.usecase.context import Context
from books.usecase.years import first_book_day, get_year, list_years

MAX_MONTHS = 120


class AccountAmount(Output):
    account_code: str
    account_name: str
    category: Category
    report_line: str
    # 科目の残高がふつう出る側を正とする
    amount: int


class BalanceSheet(Output):
    date: date
    year: int
    # 資産と事業主貸
    debits: list[AccountAmount]
    # 負債、元入金、事業主借
    credits: list[AccountAmount]
    # その年の、控除前の所得
    income_amount: int
    debit_total: int
    credit_total: int
    is_balanced: bool
    # 前の年分を締めていないので、期首残高が変わりうる
    is_opening_provisional: bool


class StatementRow(Output):
    key: str
    name: str
    is_total: bool
    amount: int
    monthly: list[int]
    accounts: list[StatementAccount]


class StatementAccount(Output):
    account_code: str
    account_name: str
    amount: int
    monthly: list[int]


class IncomeStatement(Output):
    year: int
    return_type: ReturnType
    include_adjustments: bool
    months: list[str]
    rows: list[StatementRow]
    # 収益の合計、費用の合計、控除前の所得
    revenue_amount: int
    expense_amount: int
    income_amount: int


class TrendPoint(Output):
    month: str
    # 事業主貸は、事業に残っている資産ではないので含めない
    asset_amount: int
    liability_amount: int
    net_amount: int


class TrendAccount(Output):
    account_code: str
    account_name: str
    category: Category
    amounts: list[int]


class AssetTrend(Output):
    include_adjustments: bool
    points: list[TrendPoint]
    accounts: list[TrendAccount]


class LedgerRow(Output):
    entry: EntryRef
    entry_date: date
    kind: EntryKind
    description: str
    partner_name: str | None
    counter_accounts: list[str]
    side: Literal["DEBIT", "CREDIT"]
    amount: int
    balance_amount: int
    posted_at: str
    # この仕訳が打ち消した仕訳
    reverses_entry_no: int | None


class Ledger(Output):
    account_code: str
    account_name: str
    category: Category
    # 残高がふつう出る側。balance_amount は、この側を正とする
    normal_side: Literal["DEBIT", "CREDIT"]
    opening_amount: int
    rows: list[LedgerRow]
    debit_total: int
    credit_total: int
    closing_amount: int


def period_year(ctx: Context, start: date, end: date) -> FiscalYear:
    """1 つの年分の中の期間であることを確かめ、その年分を返す。"""
    if start > end:
        raise unprocessable(
            "invalid_period", "期間の終わりが、始まりより前です", [("/query/to", "始まり以後の日")]
        )
    if start.year != end.year:
        raise unprocessable(
            "invalid_period",
            "2 つの年分にまたがる期間です",
            [("/query/to", "始まりと同じ年の日にしてください")],
        )
    return get_year(ctx, start.year)


# 貸借対照表


def balance_sheet(ctx: Context, day: date) -> BalanceSheet:
    year = get_year(ctx, day.year)
    accounts = balances.load_accounts(ctx)
    current = balances.at(ctx, day, balances.openings(ctx)[day.year])
    debits: list[AccountAmount] = []
    credits: list[AccountAmount] = []
    income = 0
    for code, info in accounts.items():
        amount = current.get(code, 0)
        if info.category in ("REVENUE", "EXPENSE"):
            income -= amount
        elif amount:
            (debits if info.sign > 0 else credits).append(_account(info, amount * info.sign))
    debit_total = sum(x.amount for x in debits)
    credit_total = sum(x.amount for x in credits) + income
    return BalanceSheet(
        date=day,
        year=year.year,
        debits=debits,
        credits=credits,
        income_amount=income,
        debit_total=debit_total,
        credit_total=credit_total,
        is_balanced=debit_total == credit_total,
        is_opening_provisional=any(
            y.state == "OPEN" for y in list_years(ctx).items if y.year < year.year
        ),
    )


def _account(info: AccountInfo, amount: int) -> AccountAmount:
    return AccountAmount(
        account_code=info.code,
        account_name=info.name,
        category=info.category,
        report_line=info.report_line,
        amount=amount,
    )


# 損益計算書


def income_statement_of(
    ctx: Context, start: date, end: date, *, include_adjustments: bool
) -> IncomeStatement:
    year = period_year(ctx, start, end)
    return_type = year.settings.return_type
    accounts = balances.load_accounts(ctx)
    months = range(start.month, end.month + 1)
    amounts: dict[str, list[int]] = defaultdict(lambda: [0] * len(months))
    for m in balances.movements(ctx, start, end, include_adjustments=include_adjustments):
        info = accounts[m.account]
        if info.category in ("REVENUE", "EXPENSE"):
            amounts[m.account][m.month - start.month] += m.amount * info.sign

    by_line: dict[str, list[StatementAccount]] = defaultdict(list)
    for code, info in accounts.items():
        if any(amounts.get(code, ())):
            # 使えず行き先も無い行は、そのまま示す。貸借と合わせるため
            line = destination(info.report_line, return_type) or info.report_line
            by_line[line].append(
                StatementAccount(
                    account_code=code,
                    account_name=info.name,
                    amount=sum(amounts[code]),
                    monthly=amounts[code],
                )
            )
    layout = income_statement.LAYOUTS[return_type]
    filled = income_statement.fill(
        layout,
        {
            line: [sum(column) for column in zip(*(x.monthly for x in found), strict=True)]
            for line, found in by_line.items()
        },
        len(months),
    )

    def total(category: Category) -> int:
        return sum(
            sum(amount) * (-1 if accounts[code].report_line == "CLOSING_INVENTORY" else 1)
            for code, amount in amounts.items()
            if accounts[code].category == category
        )

    return IncomeStatement(
        year=year.year,
        return_type=return_type,
        include_adjustments=include_adjustments,
        months=[f"{year.year}-{m:02}" for m in months],
        rows=[
            StatementRow(
                key=row.key,
                name=row.name,
                is_total=row.is_total,
                amount=sum(filled[row.key]),
                monthly=filled[row.key],
                accounts=by_line.get(row.key, []),
            )
            for row in layout
        ],
        revenue_amount=total("REVENUE"),
        expense_amount=total("EXPENSE"),
        income_amount=sum(filled["INCOME"]),
    )


# 資産推移


def asset_trend(ctx: Context, first: str, last: str, *, include_adjustments: bool) -> AssetTrend:
    """月末ごとの資産と負債。

    決算の仕訳を除くのは、それぞれの年分の中だけとする。次の年分の期首残高には含める。
    """
    start, end = _month(first), _month(last)
    months = _months(start, end)
    openings = balances.openings(ctx)
    accounts = {
        code: info
        for code, info in balances.load_accounts(ctx).items()
        if info.category in ("ASSET", "LIABILITY")
    }
    changes: dict[tuple[int, int], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for m in balances.movements(
        ctx,
        date(start.year, 1, 1),
        date(end.year, 12, 31),
        include_adjustments=include_adjustments,
    ):
        changes[m.year, m.month][m.account] += m.amount

    points: list[TrendPoint] = []
    amounts: dict[str, list[int]] = defaultdict(list)
    current: dict[str, int] = {}
    first_month = first_book_day(ctx).replace(day=1)
    seen: set[int] = set()
    for month in _months(date(start.year, 1, 1), end):
        # 帳簿の開始より前の月は返さない
        if month.year not in openings or month < first_month:
            continue
        if month.year not in seen:
            seen.add(month.year)
            current = dict(openings[month.year])
        current = balances.add(current, changes[month.year, month.month])
        if month not in months:
            continue
        totals = {"ASSET": 0, "LIABILITY": 0}
        for code, info in accounts.items():
            amount = current.get(code, 0) * info.sign
            amounts[code].append(amount)
            totals[info.category] += amount
        points.append(
            TrendPoint(
                month=f"{month:%Y-%m}",
                asset_amount=totals["ASSET"],
                liability_amount=totals["LIABILITY"],
                net_amount=totals["ASSET"] - totals["LIABILITY"],
            )
        )
    return AssetTrend(
        include_adjustments=include_adjustments,
        points=points,
        accounts=[
            TrendAccount(
                account_code=code,
                account_name=accounts[code].name,
                category=accounts[code].category,
                amounts=values,
            )
            for code, values in amounts.items()
            if any(values)
        ],
    )


def _month(value: str) -> date:
    return date.fromisoformat(f"{value}-01")


def _months(start: date, end: date) -> list[date]:
    if start > end:
        raise unprocessable(
            "invalid_period", "期間の終わりが、始まりより前です", [("/query/to", "始まり以後の月")]
        )
    count = (end.year - start.year) * 12 + end.month - start.month + 1
    if count > MAX_MONTHS + 11:
        raise unprocessable(
            "invalid_period",
            "期間が長すぎます",
            [("/query/from", f"{MAX_MONTHS} か月までにしてください")],
        )
    zero = start.year * 12 + start.month - 1
    return [date((zero + i) // 12, (zero + i) % 12 + 1, 1) for i in range(count)]


# 総勘定元帳


def ledger(ctx: Context, account_code: str, start: date, end: date) -> Ledger:
    period_year(ctx, start, end)
    info = balances.load_accounts(ctx).get(account_code)
    if info is None:
        raise not_found("勘定科目")
    opening = balances.openings(ctx)[start.year]
    return _ledger(ctx, info, opening, start, end)


def ledgers(ctx: Context, year: int) -> list[Ledger]:
    """残高か動きのある、すべての科目の 1 年分。"""
    opening = balances.openings(ctx)[get_year(ctx, year).year]
    found = [
        _ledger(ctx, info, opening, date(year, 1, 1), date(year, 12, 31))
        for info in balances.load_accounts(ctx).values()
    ]
    return [x for x in found if x.rows or x.opening_amount]


def _ledger(
    ctx: Context, info: AccountInfo, opening: balances.Balances, start: date, end: date
) -> Ledger:
    before = opening
    if start > date(start.year, 1, 1):
        before = balances.at(ctx, start - timedelta(days=1), opening)
    balance = before.get(info.code, 0) * info.sign
    x, other, a = schema.posted_line, schema.posted_line.alias(), schema.account
    p, r = schema.partner, schema.journal_entry.alias()
    lines = ctx.connection.execute(
        select(x, p.c.name.label("partner_name"), r.c.entry_no.label("reverses_entry_no"))
        .outerjoin(p, p.c.id == x.c.partner_id)
        .outerjoin(r, r.c.id == x.c.reverses_entry_id)
        .where(
            x.c.account_code == info.code,
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            x.c.base_kind != "OPENING",
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ).all()
    counters: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in ctx.connection.execute(
        select(other.c.entry_id, other.c.side, a.c.name)
        .join(a, a.c.code == other.c.account_code)
        .where(
            other.c.entry_id.in_(
                select(x.c.entry_id).where(
                    x.c.account_code == info.code,
                    x.c.entry_date >= start.isoformat(),
                    x.c.entry_date <= end.isoformat(),
                )
            )
        )
        .order_by(other.c.entry_id, other.c.line_no)
    ):
        names = counters[row.entry_id, row.side]
        if row.name not in names:
            names.append(row.name)

    opening_amount = balance
    rows = []
    totals = {"DEBIT": 0, "CREDIT": 0}
    for line in lines:
        balance += line.signed_amount * info.sign
        totals[line.side] += line.amount
        rows.append(
            LedgerRow(
                entry=EntryRef(id=line.entry_id, entry_no=line.entry_no),
                entry_date=line.entry_date,
                kind=line.kind,
                description=line.description,
                partner_name=line.partner_name,
                counter_accounts=counters[line.entry_id, journal.OPPOSITE[line.side]],
                side=line.side,
                amount=line.amount,
                balance_amount=balance,
                posted_at=line.posted_at,
                reverses_entry_no=line.reverses_entry_no,
            )
        )
    return Ledger(
        account_code=info.code,
        account_name=info.name,
        category=info.category,
        normal_side="DEBIT" if info.sign > 0 else "CREDIT",
        opening_amount=opening_amount,
        rows=rows,
        debit_total=totals["DEBIT"],
        credit_total=totals["CREDIT"],
        closing_amount=balance,
    )
