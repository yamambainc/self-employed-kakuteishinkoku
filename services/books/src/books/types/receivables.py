"""請求と源泉徴収の型。"""

from datetime import date

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import EntryRef, LinkedDocument
from books.types.values import MAX_AMOUNT


class SalesLine(Input):
    account_code: str = "sales"
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    tax_category_code: str | None = None


class InvoiceFields(Input):
    partner_id: str
    invoice_no: str | None = Field(default=None, min_length=1, max_length=60)
    accrual_date: date = Field(strict=False)
    total_amount: int = Field(gt=0, le=MAX_AMOUNT)
    withholding_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    description: str = Field(default="", max_length=200)
    # 売上の行。帳簿の開始日より前の請求では、売上を計上しないので空にする
    sales_lines: list[SalesLine] = Field(default=[], max_length=20)


class InvoiceInput(InvoiceFields):
    document_ids: list[str] = Field(default=[], max_length=50)


class InvoicePatch(Input):
    """省いた項目は変えない。金額や発生日を変えると、売上の仕訳を訂正する。"""

    partner_id: str | None = None
    invoice_no: str | None = Field(default=None, min_length=1, max_length=60)
    accrual_date: date | None = Field(default=None, strict=False)
    total_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    withholding_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    description: str | None = Field(default=None, max_length=200)
    sales_lines: list[SalesLine] | None = Field(default=None, max_length=20)


class Allocated(Output):
    """1 つの請求への、1 回の割り当て。"""

    settlement_id: str
    settled_on: date
    entry: EntryRef
    cash_amount: int
    withholding_amount: int
    fee_amount: int
    bad_debt_amount: int


class Invoice(Output):
    id: str
    partner_id: str
    partner_name: str
    invoice_no: str | None
    accrual_date: date
    total_amount: int
    # 源泉徴収される見込みの額
    withholding_amount: int
    # as_of の日の残高
    balance_amount: int
    description: str
    sales_lines: list[SalesLine]
    allocations: list[Allocated]
    entry: EntryRef | None
    documents: list[LinkedDocument]
    # 帳簿の開始日より前から残る請求
    is_opening: bool
    # 入金を終えた請求で、源泉徴収された額が見込みと違う
    has_withholding_difference: bool
    voided_at: str | None


class InvoiceList(Output):
    as_of: date
    items: list[Invoice]
    total_balance: int
    # 帳簿の売掛金の残高
    ledger_balance: int


class Withholding(Output):
    """支払者ごとの、源泉徴収の対象の収入と税額。"""

    partner_id: str
    partner_name: str
    revenue_amount: int
    withheld_amount: int
    # そのうち、まだ入金していない報酬に対応する額
    unreceived_amount: int


class WithholdingList(Output):
    items: list[Withholding]
    withheld_total: int
    unreceived_total: int
