"""証憑の型。"""

from datetime import date
from typing import Literal

from pydantic import Field
from service_platform import paging
from service_platform.api import Input, Output

from books.types.journal import EntryRef
from books.types.values import MAX_AMOUNT

UserKind = Literal["RECEIPT", "INVOICE_ISSUED", "INVOICE_RECEIVED", "OTHER"]
Kind = Literal[
    "RECEIPT",
    "INVOICE_ISSUED",
    "INVOICE_RECEIVED",
    "IMPORT_FILE",
    "CERTIFICATE",
    "GENERATED",
    "OTHER",
]
ReceivedAs = Literal["ELECTRONIC", "PAPER_COPY"]


class DocumentFields(Input):
    kind: UserKind
    received_as: ReceivedAs
    transaction_date: date | None = Field(default=None, strict=False)
    amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    partner_id: str | None = None
    # 登録と同時に結び付ける仕訳
    journal_entry_id: str | None = None


class DocumentPatch(Input):
    transaction_date: date | None = Field(default=None, strict=False)
    amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    partner_id: str | None = None


class DocumentLink(Output):
    id: str
    entry: EntryRef
    entry_date: date
    description: str


class Document(Output):
    id: str
    kind: Kind
    received_as: ReceivedAs
    file_name: str
    media_type: str
    byte_size: int
    transaction_date: date | None
    amount: int | None
    partner_id: str | None
    partner_name: str | None
    created_at: str
    voided_at: str | None
    void_reason: str | None
    # 元のファイルも無いことを確かめた日時
    file_lost_at: str | None
    can_preview: bool
    # 同じ内容のファイルを、ほかにも登録しているか
    has_same_file: bool
    # 打ち消されていない仕訳との結び付け
    links: list[DocumentLink]


class DocumentPage(paging.Page):
    items: list[Document]


class DocumentQuery(Input):
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    partner_id: str | None = None
    linked: bool | None = None
    voided: bool = False


class DocumentLinkInput(Input):
    journal_entry_id: str
