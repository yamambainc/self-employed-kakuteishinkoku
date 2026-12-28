"""確認の型。"""

from typing import Literal

from service_platform.api import Input, Output

Code = Literal[
    "COPIED_SETTINGS",
    "PRIOR_TAXABLE_PERIOD",
    "OTHER_TAXABLE_SALES",
    "BLUE_RETURN_APPROVAL",
    "CONSUMPTION_TAX_NOTICE",
]
Answer = Literal["YES", "NO", "NONE", "EXISTS"]


class Confirmation(Output):
    code: Code
    question: str
    answer: Answer | None
    confirmed_at: str | None
    # 締めるために、答えが要るか
    is_required: bool


class ConfirmationList(Output):
    items: list[Confirmation]


class ConfirmationInput(Input):
    code: Code
    answer: Answer
