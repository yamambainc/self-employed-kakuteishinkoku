"""確認の型。"""

from typing import Literal

from service_platform.api import Input, Output

Code = Literal[
    "COPIED_SETTINGS",
    "UNSUPPORTED_INCOME",
    "UNSUPPORTED_TAX_CREDIT",
    "UNSUPPORTED_DEDUCTION",
    "UNSUPPORTED_LOSS",
    "ELECTRONIC_BOOKS_KEPT",
    "ELECTRONIC_BOOKS_NOTICE",
    "UNPAID_WITHHOLDING",
]
Answer = Literal["YES", "NO", "NONE", "EXISTS"]


class Confirmation(Output):
    code: Code
    question: str
    answer: Answer | None
    # この答えだと、所得税の書類を出力できない
    is_blocking: bool


class ConfirmationList(Output):
    items: list[Confirmation]


class ConfirmationInput(Input):
    code: Code
    answer: Answer
