"""取り込んだファイルの期間から、食い違い、残高のつながり、足りない期間を求める。"""

from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from typing import NamedTuple

from books.domain.statement import LineKey

DAY = timedelta(days=1)


@dataclass(frozen=True)
class Coverage:
    """1 つのファイルが対象とする期間と、その前の残高。"""

    period_from: date
    period_to: date
    exported_on: date
    opening_amount: int | None
    closing_amount: int | None = None

    @property
    def complete_to(self) -> date:
        """その日の全体を含む、最後の日。作成日以後は、途中までの内容とみなす。"""
        return min(self.period_to, self.exported_on - DAY)

    def covers(self, day: date) -> bool:
        return self.period_from <= day <= self.period_to

    def is_complete(self, day: date) -> bool:
        return self.period_from <= day <= self.complete_to


class Period(NamedTuple):
    start: date
    end: date


def conflicting_days(
    existing: Sequence[Coverage],
    existing_lines: Mapping[date, AbstractSet[LineKey]],
    new: Coverage,
    new_lines: Mapping[date, AbstractSet[LineKey]],
) -> list[date]:
    """取込済みの明細と合わない日。"""
    days = []
    day = new.period_from
    while day <= new.period_to:
        covering = [c for c in existing if c.covers(day)]
        if covering:
            old_set = existing_lines.get(day, frozenset())
            new_set = new_lines.get(day, frozenset())
            old_complete = any(c.is_complete(day) for c in covering)
            new_complete = new.is_complete(day)
            if old_complete and new_complete:
                agrees = old_set == new_set
            elif old_complete:
                agrees = new_set <= old_set
            elif new_complete:
                agrees = old_set <= new_set
            else:
                agrees = old_set <= new_set or new_set <= old_set
            if not agrees:
                days.append(day)
        day += DAY
    return days


def balance_after(
    day: date, coverages: Iterable[Coverage], daily_totals: Mapping[date, int]
) -> int | None:
    """day の終わりの残高。day の全体を含むファイルが無ければ None。"""
    for c in coverages:
        if c.is_complete(day) and c.opening_amount is not None:
            moved = sum(t for d, t in daily_totals.items() if c.period_from <= d <= day)
            return c.opening_amount + moved
        if c.is_complete(day) and c.closing_amount is not None:
            # 残高のつながりで補った、明細の無い間
            return c.closing_amount
    return None


class _Between(NamedTuple):
    """続けて取り込んだ 2 つのファイルの、間の期間と、その前後の残高。"""

    period: Period
    before: int
    after: int


def _between(coverages: Sequence[Coverage]) -> list[_Between]:
    """前後の残高がどちらも分かる、ファイルの間。"""
    found = []
    for c in coverages:
        following = min(
            (x for x in coverages if x.period_to > c.period_to),
            key=lambda x: x.period_from,
            default=None,
        )
        if following is None or c.closing_amount is None or following.opening_amount is None:
            continue
        period = Period(c.complete_to + DAY, following.period_from - DAY)
        if period.start <= period.end:
            found.append(_Between(period, c.closing_amount, following.opening_amount))
    return found


def bridged(coverages: Sequence[Coverage]) -> list[Coverage]:
    """明細の無かった間を、残高のつながりで補う。

    前のファイルの最後の残高と、次のファイルの最初の残高が同じなら、間に明細は無かったとみなす。
    同じ額の入金と出金が両方とも抜けていると、見つけられない。
    食い違いの検出には使わない。その間の明細が、本当に無いと確かめたわけではないため。
    """
    return [
        *coverages,
        *(_unchanged(*x.period, x.before) for x in _between(coverages) if x.before == x.after),
    ]


def disconnected(coverages: Sequence[Coverage]) -> list[Period]:
    """前後の残高が違い、明細が抜けていると分かる間。"""
    return [x.period for x in _between(coverages) if x.before != x.after]


def outside(coverage: Coverage, periods: Iterable[Period]) -> list[Coverage]:
    """coverage のうち、periods に含まれない部分。"""
    rest = [Period(coverage.period_from, coverage.complete_to)]
    for p in periods:
        rest = [
            part
            for r in rest
            for part in (
                Period(r.start, min(r.end, p.start - DAY)),
                Period(max(r.start, p.end + DAY), r.end),
            )
            if part.start <= part.end
        ]
    return [Coverage(r.start, r.end, r.end + DAY, None) for r in rest]


def before_first(coverages: Sequence[Coverage], start: date, opening_amount: int) -> list[Coverage]:
    """start から最初のファイルまでの間。帳簿の残高と、最初のファイルの前の残高が同じときに補う。"""
    first = min(coverages, key=lambda c: c.period_from, default=None)
    if first is None or first.period_from <= start or first.opening_amount != opening_amount:
        return []
    return [_unchanged(start, first.period_from - DAY, opening_amount)]


def _unchanged(start: date, end: date, amount: int) -> Coverage:
    """明細が無く、残高の変わらなかった間。"""
    return Coverage(start, end, end + DAY, None, amount)


def missing_periods(
    coverages: Iterable[Coverage], start: date | None = None, end: date | None = None
) -> list[Period]:
    """全体を含むファイルが無い期間。start と end を省くと、ファイルの間だけを見る。"""
    spans = sorted(
        (c.period_from, c.complete_to) for c in coverages if c.period_from <= c.complete_to
    )
    if not spans:
        return [Period(start, end)] if start and end and start <= end else []
    cursor = start or spans[0][0]
    missing = []
    for begin, finish in spans:
        if begin > cursor:
            gap_end = begin - DAY if end is None else min(begin - DAY, end)
            if cursor <= gap_end:
                missing.append(Period(cursor, gap_end))
        cursor = max(cursor, finish + DAY)
    if end is not None and cursor <= end:
        missing.append(Period(cursor, end))
    return missing
