"""計算方法ごとの納付額の比較。"""

from __future__ import annotations

from dataclasses import dataclass, replace

from books.domain.consumption_tax.calculate import calculate
from books.domain.consumption_tax.liability import (
    LiabilityInput,
    can_use_simplified,
    can_use_special,
)
from books.domain.consumption_tax.model import Method, Rules, Stopped, StopReason, TaxInput


@dataclass(frozen=True)
class Choice:
    method: Method
    uses_special: bool
    available: bool | None
    """選べるか。金額が足りず、判定できなければ None。"""
    annual: int | None
    """中間納付を引く前の年税額。計算を止めたときは None。"""
    stopped: tuple[StopReason, ...] = ()


def compare(
    data: TaxInput, liability: LiabilityInput, rules: Rules, *, has_simplified_notice: bool
) -> list[Choice]:
    """本則、簡易、特例の年税額。選べないものも、available を偽にして返す。

    簡易課税の届出の効力がある年は、本則を選べない。
    """
    simplified = can_use_simplified(
        data.year, liability.base_period_sales, rules, has_notice=has_simplified_notice
    )
    candidates: list[tuple[Method, bool, bool | None]] = [
        (Method.STANDARD, False, None if simplified is None else not simplified)
    ]
    # 事業区分が無い売上だけの年では、簡易課税を計算できない
    if any(x.simplified_category for x in data.lines if x.side == "SALE"):
        candidates.append((Method.SIMPLIFIED, False, simplified))
    special = can_use_special(liability, rules)
    if special is not False:
        candidates.append((data.method, True, special))
    found = []
    for method, uses_special, available in candidates:
        result = calculate(replace(data, method=method, uses_special=uses_special), rules)
        if isinstance(result, Stopped):
            found.append(Choice(method, uses_special, available, None, result.reasons))
        else:
            found.append(Choice(method, uses_special, available, result.totals.annual))
    return found
