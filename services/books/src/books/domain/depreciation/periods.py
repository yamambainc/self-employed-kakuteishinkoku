"""月数の数え方。月の途中で使い始めた月と、手放した月も、1 か月と数える。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from arithmetic import Ratio

from books.domain.depreciation.model import Asset, DepreciationInputError, Usage


def service_period(asset: Asset, year: int) -> tuple[date, date] | None:
    """その年に事業で使った期間。無ければ None。"""
    start = max(asset.service_started_on, date(year, 1, 1))
    end = date(year, 12, 31)
    if asset.disposal is not None:
        end = min(end, asset.disposal.on)
    return (start, end) if start <= end else None


def count_months(start: date, end: date) -> int:
    """start の月から end の月までの、両端を含む月数。"""
    return (end.year - start.year) * 12 + end.month - start.month + 1


def full_months(start: date, end: date) -> int:
    """start から end の前日までに過ぎた、満の月数。"""
    months = (end.year - start.year) * 12 + end.month - start.month
    return months - 1 if end.day < start.day else months


def business_ratio(usages: Sequence[Usage], start: date, end: date) -> Ratio:
    """期間の割合。途中で変わるときは、月数で加重する。

    月の途中で変わった月には、その月の最初の日（使い始めた月では使い始めた日）の割合を使う。
    """
    ratios = []
    for no in range(count_months(start, end)):
        month = start.month - 1 + no
        first = date(start.year + month // 12, month % 12 + 1, 1)
        ratios.append(ratio_on(usages, max(first, start)))
    if all(r == ratios[0] for r in ratios):
        return ratios[0]
    denominator = 1
    for ratio in set(ratios):
        denominator *= ratio.den
    total = sum(r.num * (denominator // r.den) for r in ratios)
    return Ratio(total, denominator * len(ratios))


def ratio_on(usages: Sequence[Usage], day: date) -> Ratio:
    found = [u.ratio for u in usages if u.valid_from <= day <= u.valid_to]
    if len(found) != 1:
        raise DepreciationInputError("usage", f"{day} の事業で使う割合が、1 つに決まらない")
    return found[0]
