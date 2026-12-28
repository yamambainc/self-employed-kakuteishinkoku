"""取引の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output

from books.domain.statement import Direction, KindCode
from books.types.asset_candidates import AssetReviewInput
from books.types.journal import (
    EntryContent,
    EntryRef,
    JournalEntry,
)
from books.types.sources import LineOrigin, SourceLine


class LedgerLine(Output):
    """口座やカードの明細。取引の日付と金額の根拠になる。"""

    id: str
    source_id: str
    source_name: str
    account_code: str
    account_name: str
    line_date: date
    direction: Direction
    amount: int
    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None
    origins: list[LineOrigin]


class RelatedTransaction(Output):
    """返金の、元の支払い。"""

    id: str
    line_date: date
    amount: int
    counterparty: str | None
    entry: EntryRef | None


class Transaction(Output):
    id: str
    line_date: date
    direction: Direction
    amount: int
    # 相手の名前。明細に無ければ、結び付いた利用明細の店名
    counterparty: str | None
    description: str | None
    status: Literal["unposted", "posted"]
    entry: EntryRef | None
    entry_accounts: list[str]
    ledger_lines: list[LedgerLine]
    detail_lines: list[SourceLine]
    is_merged: bool
    # カードの支払いの取消や返金か
    is_card_refund: bool
    related: RelatedTransaction | None


class StatusCounts(Output):
    unposted: int
    posted: int


class TransactionPage(paging.Page):
    items: list[Transaction]
    counts: StatusCounts


class TransactionQuery(Input):
    status: Literal["unposted", "posted"] | None = None
    source_id: str | None = None
    direction: Direction | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    q: str | None = None


class PostingInput(Input):
    """entry か existing_entry_id の、どちらか 1 つを送る。"""

    entry: EntryContent | None = None
    existing_entry_id: str | None = None
    acknowledged_entry_ids: list[str] = Field(default=[], max_length=50)
    # 返金のとき、元の支払いの取引
    related_transaction_id: str | None = None
    # 額の大きい経費を、固定資産でないと確かめたとき
    asset_review: AssetReviewInput | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.entry is None) == (self.existing_entry_id is None):
            raise ValueError("entry か existing_entry_id の、どちらか 1 つを送ってください")
        return self


class PostingResult(Output):
    transaction: Transaction
    entry: JournalEntry


class LineLinkInput(Input):
    transaction_id: str


class LinkResult(Output):
    transaction: Transaction
    line: SourceLine
    # 明細から見た、取引の日付と金額の差
    days_apart: int
    amount_difference: int


class LinkCandidate(Output):
    """利用明細と同じ支払いかもしれない、口座の取引。"""

    transaction: Transaction
    has_same_approval_no: bool
    # 明細から見た、取引の日付と金額の差
    days_apart: int
    amount_difference: int


class LinkCandidateList(Output):
    items: list[LinkCandidate]


class MergeInput(Input):
    other_transaction_id: str
