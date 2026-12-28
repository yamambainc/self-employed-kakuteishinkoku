"""源泉徴収された後の入金の額から、請求の額を求める。"""

from __future__ import annotations

from dataclasses import dataclass

from arithmetic import Ratio, Rounding, divide
from taxrules import RuleSet

# 報酬の額は、この単位の額とみなす。偶然に一致する入金を減らすため
UNIT = 1000


@dataclass(frozen=True)
class Billed:
    """請求の額と、引かれた源泉徴収税額。"""

    total: int
    withheld: int


@dataclass(frozen=True)
class _Form:
    """報酬の額から、請求の額と、源泉徴収の対象の額を求める式。"""

    is_taxed: bool
    # 請求書で消費税を分けていれば、税抜の額から引く
    is_withheld_from_total: bool

    def bill(self, fee: int, rate: Ratio, rule: RuleSet) -> Billed:
        tax = divide(fee * rate.num, rate.den, Rounding.FLOOR) if self.is_taxed else 0
        total = fee + tax
        return Billed(total, rule.calculate(total if self.is_withheld_from_total else fee))


# 当てはまりやすい順
_FORMS = (_Form(True, False), _Form(True, True), _Form(False, False))


def find_bill(received: int, rate: Ratio, rule: RuleSet) -> Billed | None:
    """手取りが received になる請求。どの式でも、報酬が UNIT の倍数にならなければ None。

    rate は消費税と地方消費税を合わせた率、rule は源泉徴収の税額の表。
    """
    for form in _FORMS:
        # 手取りは、報酬が増えると増える。手取りが received に届く、最も小さい報酬を探す
        low, high = 1, received * 2 // UNIT + 2
        while low < high:
            middle = (low + high) // 2
            if _net(form.bill(middle * UNIT, rate, rule)) < received:
                low = middle + 1
            else:
                high = middle
        found = form.bill(low * UNIT, rate, rule)
        if _net(found) == received:
            return found
    return None


def _net(billed: Billed) -> int:
    return billed.total - billed.withheld
