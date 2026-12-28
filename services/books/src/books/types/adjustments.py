"""計算から作る決算の仕訳の型。"""

from datetime import date
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import (
    InvoiceStatus,
    JournalEntry,
    Side,
)

Status = Literal["NONE", "MISSING", "STALE", "CURRENT"]


class PlannedLine(Output):
    side: Side
    account_code: str
    amount: int
    partner_id: str | None = None
    tax_category_code: str | None = None
    tax_date: date | None = None
    invoice_status: InvoiceStatus | None = None


class PlannedEntry(Output):
    """計算の結果から作る仕訳。key は、同じ対象の仕訳を見分ける値。"""

    key: str
    entry_date: date
    description: str
    lines: list[PlannedLine]


class CalculationProblem(Output):
    """計算できない理由。"""

    code: str
    message: str
    # 固定資産の ID
    target_id: str | None = None


class PrivateShare(Output):
    """家事按分の根拠。同じ割合で分ける仕訳のまとまり。"""

    account_name: str
    entry_date: date
    # まとまりの税込の合計と、事業で使う割合、除く家事の分
    total_amount: int
    business_num: int
    business_den: int
    private_amount: int
    basis_note: str
    # 同じ科目を分けた理由。税区分と、控除の根拠
    tax_note: str


class AdjustmentPlan(Output):
    year: int
    status: Status
    # 登録するときに送る値。確かめた内容と違う仕訳が登録されることを防ぐ
    input_hash: str
    entries: list[PlannedEntry]
    registered: list[JournalEntry]
    problems: list[CalculationProblem]
    # 家事按分だけ
    shares: list[PrivateShare] = []


class ApplyInput(Input):
    expected_input_hash: str = Field(min_length=64, max_length=64)
