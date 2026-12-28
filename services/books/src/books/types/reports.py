"""帳票の型。"""

from datetime import date
from typing import Literal

from closing_contract import Category
from service_platform.api import Output

from books.types.journal import EntryKind, EntryRef
from books.types.years import ReturnType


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
