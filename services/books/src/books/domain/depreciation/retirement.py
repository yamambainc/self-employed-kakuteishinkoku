"""除却損の、事業の分と家事の分。"""

from __future__ import annotations

from dataclasses import dataclass

from arithmetic import Ratio, Rounding, multiply


@dataclass(frozen=True)
class RetirementLoss:
    expense: int
    """必要経費にする除却損。"""
    private_amount: int
    """事業主貸にする額。"""


def retirement_loss(closing_book: int, recovered: int, ratio: Ratio) -> RetirementLoss:
    """除却損 = 未償却残高 − 廃材などの価額と保険金。残りが無ければ 0 円。

    closing_book は、除却した年の償却をした後の未償却残高、ratio は除却した日の割合とする。
    """
    loss = max(0, closing_book - recovered)
    expense = multiply(loss, ratio, Rounding.FLOOR)
    return RetirementLoss(expense, loss - expense)
