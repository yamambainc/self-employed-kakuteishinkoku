"""取得日と取得価額から、選べる処理を決める。"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from taxrules import AcquisitionDate, codes

from books.domain.depreciation.calculate import NEW_METHODS_FROM
from books.domain.depreciation.model import (
    Asset,
    AssetClass,
    Rules,
    Treatment,
)
from books.domain.depreciation.periods import count_months

METHODS = (Treatment.STRAIGHT_LINE, Treatment.DECLINING_BALANCE)


def judgement_amount(gross: int, input_tax: int, *, tax_excluded: bool) -> int:
    """境界額と比べる取得価額。税抜経理では、仮払消費税にした額だけを除く。"""
    return gross - input_tax if tax_excluded else gross


def available_treatments(
    asset_class: AssetClass,
    acquired_on: date,
    amount: int,
    rules: Rules,
    *,
    is_blue: bool,
    is_rental: bool = False,
    is_short_lived: bool = False,
) -> list[Treatment]:
    """選べる処理を、既定にするものから順に返す。

    is_blue は使い始めた年分が青色申告か、is_rental は主要な業務でない貸付け用か、
    is_short_lived は使用可能期間が 1 年未満か。
    """
    if asset_class is AssetClass.DEFERRED:
        return [Treatment.DEFERRED_OPTIONAL, Treatment.DEFERRED_EQUAL]
    if acquired_on < NEW_METHODS_FROM:
        return []
    on = AcquisitionDate(acquired_on)
    limits = rules.find(codes.SMALL_ASSET_LIMIT, on)
    # 貸付け用の資産には、少額の資産の処理を使えない
    if not is_rental and (is_short_lived or amount < limits.amount("EXPENSE")):
        return [Treatment.EXPENSE]
    allowed = {
        row.key2
        for row in rules.find(codes.DEPRECIATION_METHOD, on).rows
        if row.key1 == asset_class.value
    }
    found = [method for method in METHODS if method.value in allowed]
    if is_rental:
        return found
    if amount < limits.amount("LUMP_SUM_3Y"):
        found.append(Treatment.LUMP_SUM_3Y)
    special = rules.find_optional(codes.SMALL_ASSET_SPECIAL_LIMIT, on)
    if is_blue and special is not None and amount < special.amount("UNIT"):
        found.append(Treatment.SMALL_ASSET_SPECIAL)
    return found


def special_total(assets: Iterable[Asset], year: int) -> int:
    """特例を使う資産の、その年分の取得価額の合計。使い始めた年分で数える。"""
    return sum(
        asset.cost
        for asset in assets
        if asset.treatment is Treatment.SMALL_ASSET_SPECIAL
        and asset.service_started_on.year == year
    )


def special_limit(
    year: int, rules: Rules, *, opened_on: date | None = None, closed_on: date | None = None
) -> int:
    """特例の年間の限度額。開業した年と廃業した年は、事業をした月数で割り当てる。"""
    first, last = date(year, 1, 1), date(year, 12, 31)
    start = max(first, opened_on) if opened_on else first
    end = min(last, closed_on) if closed_on else last
    if start > end:
        return 0
    # 適用期間は取得日で決まり、年の途中で終わることがある。年間の額は、その年の初日で引く
    rule = rules.find_optional(codes.SMALL_ASSET_SPECIAL_LIMIT, AcquisitionDate(first))
    return rule.amount("ANNUAL") * count_months(start, end) // 12 if rule else 0
