"""どの型も使う値の形。"""

from typing import Annotated

from pydantic import Field
from service_platform.api import Input
from service_platform.problems import text_pattern

# 個人の帳簿で足りる額とし、合計しても SQLite の整数に入る
MAX_AMOUNT = 10**13
RegistrationNo = Annotated[str, text_pattern(r"^T[0-9]{13}$", "T と 13 桁の数字で入力してください")]
CorporateNumber = Annotated[str, text_pattern(r"^[0-9]{13}$", "13 桁の数字で入力してください")]


class VoidInput(Input):
    """取り消しの理由。"""

    reason: str = Field(min_length=1, max_length=200)
