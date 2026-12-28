"""消込の型。"""

from datetime import date
from typing import Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output

from books.types.journal import InvoiceStatus, JournalEntry
from books.types.receivables import Invoice
from books.types.transactions import Transaction
from books.types.values import MAX_AMOUNT

Amount = Field(default=0, ge=0, le=MAX_AMOUNT)


class AllocationInput(Input):
    invoice_id: str
    cash_amount: int = Amount
    withholding_amount: int = Amount
    fee_amount: int = Amount
    bad_debt_amount: int = Amount

    @property
    def total(self) -> int:
        return self.cash_amount + self.withholding_amount + self.fee_amount + self.bad_debt_amount

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if self.total == 0:
            raise ValueError("割り当ての額を入力してください")
        return self


class SuggestedAllocation(Output):
    """請求を選んだときの、割り当ての初めの額。"""

    cash_amount: int
    withholding_amount: int


class ExtraLine(Input):
    """請求より多い入金の、相手科目。"""

    account_code: str
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    partner_id: str | None = None
    tax_category_code: str | None = None


class SettlementInput(Input):
    # 口座への入金で指定する
    transaction_id: str | None = None
    # 現金の受取などで、入金した科目を指定する
    cash_account_code: str | None = None
    settled_on: date = Field(strict=False)
    allocations: list[AllocationInput] = Field(min_length=1, max_length=50)
    extra_lines: list[ExtraLine] = Field(default=[], max_length=20)
    # 差し引かれた振込手数料を、支払手数料でなく、売上の値引きとして扱う
    fee_is_discount: bool = False
    # 支払手数料にするときの、控除の根拠。省くと、適格請求書は無いものとする
    fee_invoice_status: InvoiceStatus | None = None
    # 帳簿の開始より前の請求を貸倒れにするときの、税区分
    bad_debt_tax_category_code: str | None = None
    # この入金と同じ動きを表さないと確認した、登録済みの仕訳
    acknowledged_entry_ids: list[str] = Field(default=[], max_length=50)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if self.transaction_id and self.cash_account_code:
            raise ValueError("取引と、入金した科目の、どちらか 1 つを指定してください")
        cash = sum(a.cash_amount for a in self.allocations) + sum(
            x.amount for x in self.extra_lines
        )
        if not self.transaction_id and not self.cash_account_code and cash:
            raise ValueError("貸倒れだけの消込では、入金の額を 0 にしてください")
        if len({a.invoice_id for a in self.allocations}) != len(self.allocations):
            raise ValueError("同じ請求が 2 回あります")
        return self


class Settlement(Output):
    id: str
    transaction_id: str | None
    settled_on: date
    voided_at: str | None


class SettlementResult(Output):
    settlement: Settlement
    entry: JournalEntry
    invoices: list[Invoice]


class Candidate(Output):
    """入金の額に一致する、請求の組。"""

    partner_id: str
    partner_name: str
    allocations: list[CandidateAllocation]
    # 差額を振込手数料とみなした
    has_fee: bool
    # 相手の名前が、取引先の別名と一致する
    is_name_matched: bool


class CandidateAllocation(Output):
    invoice_id: str
    invoice_no: str | None
    accrual_date: date
    cash_amount: int
    withholding_amount: int
    fee_amount: int


class CandidateList(Output):
    # 相手の名前から分かる取引先
    partner_id: str | None
    candidates: list[Candidate]


class ReceiptList(Output):
    items: list[Transaction]
