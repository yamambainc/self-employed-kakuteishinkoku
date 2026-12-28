"""年分と設定の型。"""

from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output

ElectronicBooks = Literal["NONE", "SUPERIOR", "SEAMLESS"]
IncomeKind = Literal[
    "REAL_ESTATE",
    "INTEREST",
    "DIVIDEND",
    "SALARY",
    "PUBLIC_PENSION",
    "MISC_BUSINESS",
    "MISC_OTHER",
    "TRANSFER",
    "OCCASIONAL",
    "GENERAL_STOCK",
    "LISTED_STOCK",
    "LISTED_DIVIDEND",
    "FUTURES",
]


class YearSettings(Input):
    electronic_books: ElectronicBooks = "NONE"
    # その年にある、事業以外の所得
    income_kinds: list[IncomeKind] = Field(default=[], max_length=20)


class YearInput(Input):
    year: int = Field(ge=2025, le=2100)


class FilingYear(Output):
    year: int
    state: Literal["OPEN", "FINALIZED"]
    active_import_id: str | None
    settings: YearSettings


class FilingYearList(Output):
    items: list[FilingYear]
