"""年齢。その年の 12 月 31 日の現況で判定する。"""

from __future__ import annotations

from datetime import date


def age_at_year_end(birth_date: date, year: int) -> int:
    """誕生日の前日に年を取るので、1 月 1 日生まれは、前の年の 12 月 31 日に 1 つ増える。"""
    return year - birth_date.year + ((birth_date.month, birth_date.day) == (1, 1))
