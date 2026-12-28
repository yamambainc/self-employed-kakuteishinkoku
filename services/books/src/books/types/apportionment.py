"""按分の割合の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.columns import OPEN_END

Timing = Literal["ENTRY", "YEAR_END"]


class ApportionmentRuleInput(Input):
    account_code: str
    # 空なら、科目のすべての支払いに当てはめる
    partner_id: str | None = None
    # 事業で使う割合
    business_num: int = Field(ge=0, le=1_000_000)
    business_den: int = Field(gt=0, le=1_000_000)
    timing: Timing
    basis_note: str = Field(min_length=1, max_length=400)
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.business_num > self.business_den:
            raise ValueError("事業で使う割合は、100% までにしてください")
        if self.valid_from > self.valid_to:
            raise ValueError("適用期間の終わりが、始まりより前です")
        return self


class ApportionmentRulePatch(Input):
    business_num: int | None = Field(default=None, ge=0, le=1_000_000)
    business_den: int | None = Field(default=None, gt=0, le=1_000_000)
    timing: Timing | None = None
    basis_note: str | None = Field(default=None, min_length=1, max_length=400)
    valid_from: date | None = Field(default=None, strict=False)
    valid_to: date | None = Field(default=None, strict=False)


class ApportionmentRule(ApportionmentRuleInput):
    id: str
    account_name: str
    partner_name: str | None


class ApportionmentRuleList(Output):
    items: list[ApportionmentRule]


class ApplicableRule(Output):
    # 当てはまる割合が無ければ null
    rule: ApportionmentRule | None


class ApportionedAmount(Output):
    """1 つの額を、事業の分と家事の分に分けた結果。"""

    business_amount: int
    private_amount: int
    # 家事の分の科目
    private_account_code: str
