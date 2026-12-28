"""事業の分と家事の分の分け方。"""

from typing import Final

from arithmetic import Ratio, Rounding, multiply

# 額から求めた事業の割合の分母
SHARE_DENOMINATOR: Final = 10_000


def business_part(amount: int, ratio: Ratio) -> int:
    """事業の分。経費を多く見積もらないように、端数を切り捨てる。"""
    return multiply(amount, ratio, Rounding.FLOOR)


def business_share(business: int, private: int) -> int | None:
    """2 つに分けた額から分かる、事業の割合。万分率で返し、分けていなければ None。"""
    if business <= 0 or private <= 0:
        return None
    return multiply(SHARE_DENOMINATOR, Ratio(business, business + private), Rounding.HALF_UP)
