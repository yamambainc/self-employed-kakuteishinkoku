"""申告情報の入力に共通の型。"""

import re
import unicodedata
from typing import Annotated, Any, Self

from pydantic import Field, model_validator
from service_platform.api import Input

# 個人の申告で足りる額とし、合計しても SQLite の整数に入る
MAX_AMOUNT = 10**13
Yen = Annotated[int, Field(ge=0, le=MAX_AMOUNT)]

# 12 桁の数字。区切りの空白やハイフンを挟んだものも含む
_MY_NUMBER = re.compile(r"(?<![0-9])[0-9](?:[ \-‐-―−ー]?[0-9]){11}(?![ \-‐-―−ー]?[0-9])")


def has_my_number(text: str) -> bool:
    return bool(_MY_NUMBER.search(unicodedata.normalize("NFKC", text)))


class PersonalInput(Input):
    """個人の情報の入力。どの文字の欄にも、マイナンバーを受け付けない。"""

    @model_validator(mode="after")
    def _without_my_number(self) -> Self:
        if any(has_my_number(text) for text in _texts(self.model_dump())):
            raise ValueError(
                "12 桁の数字が入っています。マイナンバーは保存しないので、消してください"
            )
        return self


def _texts(value: Any) -> list[str]:
    match value:
        case str():
            return [value]
        case dict():
            return [t for v in value.values() for t in _texts(v)]
        case list():
            return [t for v in value for t in _texts(v)]
        case _:
            return []


class ReasonInput(PersonalInput):
    reason: str = Field(min_length=1, max_length=200)
