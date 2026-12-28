"""入出力の型。"""

from typing import Literal

from export_contract import Reason, Service
from pydantic import Field
from service_platform.api import Input, Output


class ExportInput(Input):
    services: list[Service] = Field(default=["books", "filing"], min_length=1, max_length=2)
    # 壊れていても、除いて続けてよいファイル
    allowed: list[AllowedFile] = Field(default=[], max_length=10_000)


class AllowedFile(Input):
    service: Service
    key: str


class BrokenFile(Output):
    """壊れているか、保管場所に無いファイル。"""

    service: Service
    key: str
    label: str
    reason: Reason
    file_name: str | None
    transaction_date: str | None
    amount: int | None
    counterparty: str | None


class Export(Output):
    """1 回の出力。

    NEEDS_CONFIRMATION では、unavailable のサービスを services から外し、problems のファイルを
    allowed に入れて、もう一度作る。FAILED で problems があるときも同じ。
    """

    id: str
    state: Literal["NEEDS_CONFIRMATION", "READY", "RUNNING", "DONE", "FAILED"]
    services: list[Service]
    # 接続できなかったサービス
    unavailable: list[Service]
    problems: list[BrokenFile]
    # 入っていないものなど、README.txt にも書いたこと。DONE で決まる
    notes: list[str]
    file_name: str
    # 入れるファイルの大きさの合計の目安と、渡し終えた大きさ
    byte_size: int
    sent_bytes: int
    # FAILED のときの理由
    reason: str | None
