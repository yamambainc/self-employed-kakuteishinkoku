"""科目と税区分の型。"""

from typing import Annotated, Literal

from closing_contract import Category
from pydantic import Field
from service_platform.api import Input, Output
from service_platform.problems import text_pattern


class Account(Output):
    code: str
    name: str
    category: Category
    report_line: str
    report_line_name: str
    default_tax_category: str | None
    system_role: str | None
    is_active: bool
    # 科目を選ぶ画面に出す説明。利用者が足した科目では空
    example: str | None
    is_common: bool
    tax_note: str | None


class AccountList(Output):
    items: list[Account]


class AccountInput(Input):
    code: Annotated[
        str,
        text_pattern(
            r"^[a-z][a-z0-9_]{0,39}$",
            "英小文字で始め、英小文字、数字、下線で入力してください",
        ),
    ]
    name: str = Field(min_length=1, max_length=40)
    report_line: str
    default_tax_category: str | None = None


class AccountPatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    report_line: str | None = None
    default_tax_category: str | None = None
    is_active: bool | None = None


class ReportLine(Output):
    code: str
    name: str
    category: Category


class ReportLineList(Output):
    items: list[ReportLine]


class TaxCategory(Output):
    code: str
    name: str
    side: str
    treatment: str
    rate_kind: str | None


class TaxCategoryList(Output):
    items: list[TaxCategory]


ReadOnlyRole = Literal[
    "RECEIVABLE",
    "TRANSFER_CLEARING",
    "OWNER_DRAW",
    "OWNER_DRAW_WITHHOLDING",
    "OWNER_CONTRIBUTION",
    "CAPITAL",
    "DEPRECIATION",
    "INPUT_TAX",
    "OUTPUT_TAX",
    "TAX_PAYABLE",
    "INTERIM_TAX_ASSET",
    "INTERIM_TAX_EXPENSE",
]
