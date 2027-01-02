"""仕訳の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output

from books.types.document_handling import DocumentStatus
from books.types.values import MAX_AMOUNT

Side = Literal["DEBIT", "CREDIT"]
InvoiceStatus = Literal["QUALIFIED", "LEDGER_ONLY", "TRANSITIONAL", "NONE"]
EntryKind = Literal["OPENING", "NORMAL", "ADJUSTMENT", "REVERSAL"]
AdjustmentType = Literal["DEPRECIATION", "APPORTIONMENT", "CONSUMPTION_TAX"]
ManagerKind = Literal[
    "OPENING",
    "INVOICE",
    "SETTLEMENT",
    "ASSET",
    "DISPOSAL",
    "DEPRECIATION",
    "APPORTIONMENT",
]


class LineInput(Input):
    side: Side
    account_code: str
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    partner_id: str | None = None
    # 省くと、科目の既定の税区分を使う
    tax_category_code: str | None = None
    tax_date: date | None = Field(default=None, strict=False)
    tax_amount: int | None = Field(default=None, ge=0)
    invoice_status: InvoiceStatus | None = None
    # 課税売上の行だけ。省くと、簡易課税の計算では年分の設定の事業区分を使う
    simplified_category: str | None = None
    # 負債の支払いの行で、計上したときの仕訳行を指す
    settles_line_id: str | None = None
    memo: str | None = Field(default=None, max_length=200)


class EntryContent(Input):
    """取引から作る仕訳の内容。"""

    entry_date: date = Field(strict=False)
    description: str = Field(default="", max_length=200)
    lines: list[LineInput] = Field(min_length=1, max_length=100)
    document_ids: list[str] = Field(default=[], max_length=50)


class EntryInput(EntryContent):
    kind: Literal["NORMAL", "ADJUSTMENT"] = "NORMAL"
    # 消費税の精算の仕訳を、利用者が登録するとき
    adjustment_type: Literal["CONSUMPTION_TAX"] | None = None
    target_year: int | None = Field(default=None, ge=2000, le=2100)

    @model_validator(mode="after")
    def _has_target(self) -> Self:
        if (self.adjustment_type is None) != (self.target_year is None):
            raise ValueError("精算の仕訳では、計算の対象の年分を指定してください")
        if self.adjustment_type and self.kind != "ADJUSTMENT":
            raise ValueError("精算の仕訳は、決算の仕訳として登録してください")
        return self


class CorrectionInput(Input):
    reason: str = Field(min_length=1, max_length=200)
    entry: EntryContent


class ReversalInput(Input):
    reason: str = Field(min_length=1, max_length=200)


class JournalLine(Output):
    id: str
    line_no: int
    side: Side
    account_code: str
    account_name: str
    amount: int
    partner_id: str | None
    partner_name: str | None
    tax_category_code: str | None
    tax_category_name: str | None
    tax_date: date | None
    tax_amount: int | None
    invoice_status: InvoiceStatus | None
    simplified_category: str | None
    # 税抜経理の消費税の行で、本体の行の番号
    tax_parent_line_no: int | None
    # 分けた消費税の行を足した、税込の額
    gross_amount: int
    settles_line_id: str | None
    memo: str | None


class EntryRef(Output):
    id: str
    entry_no: int


class EntryManager(Output):
    """仕訳を作った機能。直すときは、その機能で直す。"""

    kind: ManagerKind
    # 請求、消込、固定資産の ID。期首残高と決算の仕訳では年分
    id: str


class LinkedDocument(Output):
    id: str
    file_name: str
    media_type: str


class LinkedTransaction(Output):
    id: str
    source_name: str
    line_date: date
    signed_amount: int


class JournalEntry(Output):
    id: str
    year: int
    entry_no: int
    entry_date: date
    kind: EntryKind
    # 決算の仕訳の種類と、計算の対象の年分
    adjustment_type: AdjustmentType | None
    target_year: int | None
    description: str
    amount: int
    lines: list[JournalLine]
    reason: str | None
    actor: str
    posted_at: str
    # この仕訳が打ち消した仕訳と、この仕訳を打ち消した仕訳
    reverses: EntryRef | None
    reversed_by: EntryRef | None
    # この仕訳が訂正した仕訳と、この仕訳を訂正した仕訳
    corrects: EntryRef | None
    corrected_by: EntryRef | None
    documents: list[LinkedDocument]
    # 経費の仕訳の、証憑の扱い
    document_status: DocumentStatus
    # 領収書が無いとしたときの理由
    no_document_reason: str | None
    transactions: list[LinkedTransaction]
    managed_by: EntryManager | None
    is_changeable: bool


class EntryPage(paging.Page):
    items: list[JournalEntry]


class DocumentCandidateQuery(Input):
    # 証憑の取引日と金額。空なら、近さを並び順に使わない
    day: date | None = None
    amount: int | None = None
    # 摘要と、行の取引先の名前の部分一致
    q: str | None = None


class DocumentCandidates(Output):
    # 合いそうなものから並ぶ
    items: list[JournalEntry]
    # 一覧に入らなかったものを含む件数
    total: int


class DocumentMatchQuery(Input):
    # 証憑の金額。らしいものから並べる
    amounts: list[int]
    # 証憑の取引日
    day: date | None = None


class DocumentMatch(Output):
    """証憑の金額と一致する仕訳のうち、最も合うもの。"""

    entry: JournalEntry | None
    # 一致した金額
    amount: int | None
    # 仕訳の合計の額との一致か、どれかの行の税込の額だけとの一致か
    matched_by: Literal["TOTAL", "LINE"] | None
    # 同じ額で、証憑を結び付けられる、ほかの仕訳の数
    other_count: int
    # 一致する仕訳はあるが、どれも選べない理由
    unavailable: Literal["HAS_DOCUMENT", "YEAR_CLOSED"] | None


class CorrectionResult(Output):
    reversal: JournalEntry
    entry: JournalEntry


class EntryQuery(Input):
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    partner_id: str | None = None
    account_code: str | None = None
    account_category: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"] | None = None
    posted_from: date | None = None
    posted_to: date | None = None
    has_document: bool | None = None
    document_status: DocumentStatus | None = None
    actor: str | None = None
    q: str | None = None
    # 訂正と取り消しで打ち消された仕訳と、反対仕訳を除く
    effective_only: bool = False
    # この中の仕訳だけに絞る
    ids: frozenset[str] | None = None


def gross_lines(entry: JournalEntry) -> list[JournalLine]:
    """入力したときの税込の行。税抜経理で分けた消費税の行を、本体に戻す。"""
    return [
        x.model_copy(update={"amount": x.gross_amount})
        for x in entry.lines
        if x.tax_parent_line_no is None
    ]
