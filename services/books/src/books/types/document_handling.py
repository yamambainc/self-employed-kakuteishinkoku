"""証憑のファイルが無い経費の扱い。"""

from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from service_platform.api import Input, Output

# 紙で保管しているか、領収書が無いか
Handling = Literal["PAPER", "NONE"]
# 対象でない、ファイルがある、紙で保管、領収書が無い、決まっていない
DocumentStatus = Literal["NOT_REQUIRED", "ATTACHED", "PAPER", "NONE", "UNDECIDED"]
MAX_ENTRIES = 5000


class DocumentHandlingInput(Input):
    entry_ids: list[str] = Field(min_length=1, max_length=MAX_ENTRIES)
    # 空にすると、決まっていない状態に戻す
    handling: Handling | None
    # 領収書が無い理由
    reason: str | None = Field(default=None, max_length=200)

    @field_validator("reason")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.handling == "NONE" and self.reason is None:
            raise ValueError("領収書が無い理由を入力してください")
        if self.handling != "NONE" and self.reason is not None:
            raise ValueError("理由は、領収書が無いときだけ送ってください")
        return self


class DocumentHandlingResult(Output):
    # 扱いが変わった仕訳の数
    changed_count: int
