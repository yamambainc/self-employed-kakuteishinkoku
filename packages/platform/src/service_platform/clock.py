"""日時の取得と書式。"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def now_utc() -> str:
    """今の日時を、データベースに入れる UTC の文字列で返す。"""
    return format_utc(datetime.now(UTC))


def format_utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def today_jst() -> date:
    return datetime.now(JST).date()
