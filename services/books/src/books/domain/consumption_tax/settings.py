"""納税義務の判定に合う、年分の設定。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from books.domain.consumption_tax.liability import (
    Liability,
    LiabilityInput,
    LiabilityReason,
    can_use_simplified,
    can_use_special,
    judge_liability,
    special_code,
)
from books.domain.consumption_tax.model import Rules

type MethodSetting = Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]


def is_registered_in(year: int, registered_on: date | None) -> bool:
    """インボイスの登録を、その年に受けているか。登録日が分からなければ、受けているとみなす。"""
    return registered_on is None or registered_on <= date(year, 12, 31)


@dataclass(frozen=True)
class Recommendation:
    """答えに合う設定。"""

    liability: Liability
    method: MethodSetting | None
    """判定できなければ None。"""
    taxable_from: date | None
    """課税事業者でなければ None。"""
    special_code: str | None
    """その年分の特例。使えなければ None。"""
    is_special_available: bool | None
    """特例を使えるか。過去の売上が足りず、判定できなければ None。"""


def recommend(
    data: LiabilityInput, rules: Rules, *, registered_on: date | None, has_simplified_notice: bool
) -> Recommendation:
    """registered_on は、インボイスの登録日。"""
    liability = judge_liability(data, rules)
    special = can_use_special(data, rules)
    method: MethodSetting | None = None
    if liability.is_taxable:
        simplified = can_use_simplified(
            data.year, data.base_period_sales, rules, has_notice=has_simplified_notice
        )
        # 届出があって売上が分からないときは、届出のとおりとする
        method = "STANDARD" if simplified is False else "SIMPLIFIED"
    elif liability.is_taxable is False:
        method = "EXEMPT"
    return Recommendation(
        liability=liability,
        method=method,
        taxable_from=_taxable_from(data.year, liability, registered_on)
        if liability.is_taxable
        else None,
        special_code=None if special is False else special_code(data.year, rules),
        is_special_available=special,
    )


def _taxable_from(year: int, liability: Liability, registered_on: date | None) -> date:
    """登録だけで課税事業者になる年は登録日、ほかは 1 月 1 日。"""
    first = date(year, 1, 1)
    if liability.reasons == (LiabilityReason.REGISTERED,) and registered_on:
        return max(first, registered_on)
    return first


class SettingProblem(StrEnum):
    """設定が、判定と合わない理由。"""

    TAXABLE_BUT_EXEMPT = "TAXABLE_BUT_EXEMPT"
    """課税事業者になる条件に当たるのに、免税の設定。"""
    EXEMPT_BUT_TAXABLE = "EXEMPT_BUT_TAXABLE"
    """課税事業者になる条件に当たらないのに、課税事業者の設定。"""
    SPECIAL_NOT_AVAILABLE = "SPECIAL_NOT_AVAILABLE"
    """使えない特例を選んでいる。"""
    SIMPLIFIED_NOT_AVAILABLE = "SIMPLIFIED_NOT_AVAILABLE"
    """売上が境界額を超えるのに、簡易課税を選んでいる。"""


def find_setting_problems(
    data: LiabilityInput,
    liability: Liability,
    rules: Rules,
    *,
    method: MethodSetting,
    uses_special: bool,
) -> tuple[SettingProblem, ...]:
    """判定できない条件は、合わないとはみなさない。"""
    is_exempt = method == "EXEMPT"
    found = []
    if is_exempt and liability.is_taxable:
        found.append(SettingProblem.TAXABLE_BUT_EXEMPT)
    if not is_exempt and liability.is_taxable is False:
        found.append(SettingProblem.EXEMPT_BUT_TAXABLE)
    if uses_special and can_use_special(data, rules) is False:
        found.append(SettingProblem.SPECIAL_NOT_AVAILABLE)
    if (
        method == "SIMPLIFIED"
        and can_use_simplified(data.year, data.base_period_sales, rules, has_notice=True) is False
    ):
        found.append(SettingProblem.SIMPLIFIED_NOT_AVAILABLE)
    return tuple(found)
