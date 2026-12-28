"""証憑の型。"""

from typing import Literal, Self

from pydantic import model_validator
from service_platform.api import Input, Output


class DocumentRef(Output):
    id: str
    file_name: str
    can_preview: bool
    # 元のファイルも無いことを確かめた日時
    file_lost_at: str | None


class DocumentLink(Output):
    id: str
    filing_input_id: str | None
    loss_carryover_id: str | None


class Document(DocumentRef):
    kind: Literal["CERTIFICATE", "OTHER", "GENERATED"]
    received_as: Literal["ELECTRONIC", "PAPER_COPY"]
    media_type: str
    byte_size: int
    created_at: str
    voided_at: str | None
    links: list[DocumentLink]


class DocumentList(Output):
    items: list[Document]


class LinkInput(Input):
    """申告情報か繰越損失の、どちらか 1 つを指す。"""

    filing_input_id: str | None = None
    loss_carryover_id: str | None = None

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.filing_input_id is None) == (self.loss_carryover_id is None):
            raise ValueError("結び付ける先を 1 つ指定してください")
        return self


class DocumentFields(Input):
    kind: Literal["CERTIFICATE", "OTHER"]
    received_as: Literal["ELECTRONIC", "PAPER_COPY"]
    link: LinkInput | None = None
