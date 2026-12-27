"""`.xtx` の欄に入れる値の型。国税庁の共通ボキャブラリ(General.xsd)の型に対応する。"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

_ERAS = ((date(2019, 5, 1), 5, 2018), (date(1989, 1, 8), 4, 1988), (date(1926, 12, 25), 3, 1925))


def to_era(day: date) -> tuple[int, int]:
    """元号の番号と、その元号の年を返す。"""
    for start, code, offset in _ERAS:
        if day >= start:
            return code, day.year - offset
    raise ValueError("昭和より前の日付は扱わない")


@dataclass(frozen=True)
class TaxYear:
    year: int


@dataclass(frozen=True)
class YearMonth:
    year: int
    month: int


@dataclass(frozen=True)
class MonthDay:
    month: int
    day: int


@dataclass(frozen=True)
class Code:
    """区分(kubun)。"""

    code: int
    name: str | None = None


@dataclass(frozen=True)
class TaxOffice:
    code: str
    name: str


@dataclass(frozen=True)
class Procedure:
    code: str
    name: str


@dataclass(frozen=True)
class ZipCode:
    first: str
    last: str


@dataclass(frozen=True)
class Phone:
    area: str
    local: str
    number: str


@dataclass(frozen=True)
class BankAccount:
    """銀行などの口座。種類の番号は、共通ボキャブラリの説明にある。"""

    bank: str
    # 1:銀行 2:金庫 3:組合 4:農協 5:漁協。名前から分からなければ空
    bank_kind: str | None
    branch: str
    # 1:本店 2:支店 3:本所 4:支所 5:出張所
    branch_kind: str | None
    # 1:普通 2:当座 3:納税準備 6:貯蓄
    kind: int
    number: str


@dataclass(frozen=True)
class PostalAccount:
    """ゆうちょ銀行の貯金口座の、通帳の記号と番号。"""

    symbol: str
    number: str


@dataclass(frozen=True)
class Ref:
    """IT 部の項目への参照。行き先を選べる欄にだけ書く。"""

    target: str


type Scalar = (
    str
    | int
    | Decimal
    | date
    | TaxYear
    | YearMonth
    | MonthDay
    | Code
    | TaxOffice
    | Procedure
    | ZipCode
    | Phone
    | BankAccount
    | PostalAccount
    | Ref
)
type Values = dict[str, Scalar | list[Values]]
