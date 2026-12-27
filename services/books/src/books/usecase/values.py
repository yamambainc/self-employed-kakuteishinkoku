"""入力の値の上限。"""

from pydantic import Field
from service_platform.api import Input

# 個人の帳簿で足りる額とし、合計しても SQLite の整数に入る
MAX_AMOUNT = 10**13


class VoidInput(Input):
    """取り消しの理由。"""

    reason: str = Field(min_length=1, max_length=200)
