"""仕訳の候補の型。"""

from datetime import date
from typing import Literal

from service_platform.api import Output

from books.types.journal import InvoiceStatus, JournalEntry, Side
from books.types.withholding import WithholdingGuess

Reason = Literal[
    "REFUND",
    "TRANSFER",
    "SETTLEMENT",
    "PAYMENT",
    "RULE",
    "DOCUMENT",
    "PARTNER",
    "HISTORY",
    "WORDING",
]


class SuggestedLine(Output):
    side: Side
    account_code: str
    amount: int
    partner_id: str | None = None
    tax_category_code: str | None = None
    settles_line_id: str | None = None
    tax_date: date | None = None
    invoice_status: InvoiceStatus | None = None


class Suggestion(Output):
    reason: Reason
    title: str
    reason_detail: str
    description: str | None = None
    partner_id: str | None = None
    # 科目を決められない候補では空
    lines: list[SuggestedLine] = []
    document_ids: list[str] = []
    # 口座間の移動の、もう一方の取引
    other_transaction_id: str | None = None
    # 未払金などを計上した仕訳
    accrual_entry_id: str | None = None
    # 返金の、元の支払いの取引
    related_transaction_id: str | None = None


class SuggestionList(Output):
    # 計上済みの未払金などのうち、額が一致するもの。経費にするには、確認が要る
    payable_entry_ids: list[str]
    # 登録済みで、この取引と同じ動きを表す可能性がある仕訳
    existing_entry_candidates: list[JournalEntry]
    suggestions: list[Suggestion]
    # 源泉徴収された後の報酬の額になりうるとき、もとの請求の額
    withholding: WithholdingGuess | None = None
