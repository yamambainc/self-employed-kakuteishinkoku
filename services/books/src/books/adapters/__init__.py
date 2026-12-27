"""ファイルの形式ごとの読み取り方。形式を増やすときは、ADAPTERS に足す。"""

from collections.abc import Sequence
from typing import Final, Literal, Protocol

from books.adapters import gmo_aozora_csv, gmo_aozora_debit, gmo_aozora_zengin
from books.domain.statement import Statement

Match = Literal["YES", "MAYBE", "NO"]


class Adapter(Protocol):
    NAME: str
    LABEL: str

    @staticmethod
    def detect(content: bytes) -> Match: ...

    @staticmethod
    def parse(content: bytes) -> Statement: ...


ADAPTERS: Final[Sequence[Adapter]] = (
    gmo_aozora_zengin.GmoAozoraZengin,
    gmo_aozora_csv.GmoAozoraCsv,
    gmo_aozora_debit.GmoAozoraDebit,
)
