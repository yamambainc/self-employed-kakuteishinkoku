"""端数処理を必ず指定する割り算。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from operator import index


class Rounding(StrEnum):
    FLOOR = "FLOOR"
    CEIL = "CEIL"
    HALF_UP = "HALF_UP"


@dataclass(frozen=True)
class Ratio:
    """率。約分せず、書かれたとおりの分子と分母を持つ。"""

    num: int
    den: int

    def __post_init__(self) -> None:
        if index(self.num) < 0 or index(self.den) <= 0:
            raise ValueError(f"率は 0 以上で、分母は正の数にする: {self.num}/{self.den}")


def divide(numerator: int, denominator: int, rounding: Rounding, unit: int = 1) -> int:
    """割り算の結果を、unit 円の倍数に丸める。負の額は、絶対値を丸めてから符号を戻す。"""
    # index() は float を拒否する
    n, d, u = index(numerator), index(denominator), index(unit)
    if d <= 0 or u <= 0:
        raise ValueError("分母と単位は正の数にする")
    quotient, remainder = divmod(abs(n), d * u)
    match rounding:
        case Rounding.FLOOR:
            pass
        case Rounding.CEIL:
            quotient += remainder > 0
        case Rounding.HALF_UP:
            quotient += remainder * 2 >= d * u
        case _:
            raise ValueError(f"端数処理の指定が無い: {rounding!r}")
    return -quotient * u if n < 0 else quotient * u


def multiply(amount: int, ratio: Ratio, rounding: Rounding, unit: int = 1) -> int:
    return divide(index(amount) * ratio.num, ratio.den, rounding, unit)


def round_to_unit(amount: int, rounding: Rounding, unit: int) -> int:
    return divide(amount, 1, rounding, unit)


def tax_included(amount: int, rate: Ratio, rounding: Rounding) -> int:
    """税込の額に含まれる税額。税率が 10/100 なら、税込の額 × 10/110。"""
    return divide(index(amount) * rate.num, rate.den + rate.num, rounding)
