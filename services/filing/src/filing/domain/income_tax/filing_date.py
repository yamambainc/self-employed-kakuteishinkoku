"""申告期限と、期限内の申告として扱うかの判定。"""

from __future__ import annotations

from datetime import date, timedelta

from filing.domain.income_tax.inputs import Sent


def filing_due_on(year: int, extended_due_on: date | None = None) -> date:
    """年分の申告期限。土日なら次の月曜日。3 月 15 日から 17 日に祝日は無い。"""
    if extended_due_on is not None:
        return extended_due_on
    due = date(year + 1, 3, 15)
    return due + timedelta(days=max(0, 7 - due.weekday()) if due.weekday() >= 5 else 0)


def is_filed_on_time(today: date, due_on: date, sent: Sent | None) -> bool:
    """送信の確認の答えがあれば、それを優先する。today は日本時間の日付。"""
    if sent is Sent.ON_TIME:
        return True
    if sent is Sent.LATE:
        return False
    return today <= due_on
