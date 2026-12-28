"""仕訳ルールの型。"""

from typing import Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output

from books.domain.statement import Direction, KindCode
from books.types.values import MAX_AMOUNT


class PostingRuleInput(Input):
    name: str = Field(min_length=1, max_length=100)
    source_id: str | None = None
    direction: Direction | None = Field(default=None, strict=False)
    kind_code: KindCode | None = Field(default=None, strict=False)
    counterparty_pattern: str | None = Field(default=None, max_length=100)
    min_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    max_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    account_code: str
    partner_id: str | None = None
    tax_category_code: str | None = None
    description: str | None = Field(default=None, max_length=200)
    auto_post: bool = False
    is_active: bool = True
    priority: int = Field(default=100, ge=0, le=9999)

    @model_validator(mode="after")
    def _amounts(self) -> Self:
        if self.min_amount and self.max_amount and self.min_amount > self.max_amount:
            raise ValueError("金額の下限が上限より大きくなっています")
        return self


class PostingRulePatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    source_id: str | None = None
    direction: Direction | None = Field(default=None, strict=False)
    kind_code: KindCode | None = Field(default=None, strict=False)
    counterparty_pattern: str | None = Field(default=None, max_length=100)
    min_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    max_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    account_code: str | None = None
    partner_id: str | None = None
    tax_category_code: str | None = None
    description: str | None = Field(default=None, max_length=200)
    auto_post: bool | None = None
    is_active: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=9999)


class PostingRule(PostingRuleInput):
    id: str


class PostingRuleList(Output):
    items: list[PostingRule]
