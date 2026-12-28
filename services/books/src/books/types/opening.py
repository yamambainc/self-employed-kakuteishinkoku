"""期首残高の型。"""

from datetime import date

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import EntryRef
from books.types.values import MAX_AMOUNT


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
