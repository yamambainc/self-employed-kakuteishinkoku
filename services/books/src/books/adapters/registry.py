"""対応する形式の一覧。形式を足すときは、ここに 1 行足す。"""

from enum import Enum, unique
from typing import Self

from books.adapters import (
    gmo_aozora_csv,
    gmo_aozora_debit_csv,
    gmo_aozora_zengin_csv,
)
from books.adapters.adapter import Adapter


@unique
class StatementFormat(Enum):
    """形式の名前と、その読み取り方。

    値になる名前は、データベースの import_file.format に残り、API でも使う。登録した後は変えない。
    """

    adapter: Adapter

    def __new__(cls, code: str, adapter: Adapter) -> Self:
        member = object.__new__(cls)
        member._value_ = code
        member.adapter = adapter
        return member

    @classmethod
    def find(cls, code: str) -> Self | None:
        return next((f for f in cls if f.value == code), None)

    GMO_AOZORA_ZENGIN = "gmo_aozora_zengin_csv", gmo_aozora_zengin_csv.ADAPTER
    GMO_AOZORA_CSV = "gmo_aozora_csv", gmo_aozora_csv.ADAPTER
    GMO_AOZORA_DEBIT = "gmo_aozora_debit_csv", gmo_aozora_debit_csv.ADAPTER
