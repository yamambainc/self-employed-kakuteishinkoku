"""年分と設定の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output

from books.types.values import MAX_AMOUNT, RegistrationNo

ReturnType = Literal["BLUE", "WHITE"]
ConsumptionTaxMethod = Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]


class Settings(Input):
    return_type: ReturnType
    consumption_tax_method: ConsumptionTaxMethod
    consumption_tax_special_code: str | None = None
    taxable_from: date | None = Field(default=None, strict=False)
    base_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    specified_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    interim_national_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    interim_local_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    simplified_category: str | None = None
    tax_accounting: Literal["INCLUDED", "EXCLUDED"] = "INCLUDED"
    invoice_registration_no: RegistrationNo | None = None
    invoice_registered_on: date | None = Field(default=None, strict=False)
    # 課税事業者選択届出書の効力がある
    has_taxable_election: bool = False
    # 調整対象固定資産を買ったことなどで、免税事業者になれない
    is_exemption_restricted: bool = False
    # 特定期間の給与等の支払額。課税売上高の代わりに判定に使える
    specified_period_salary_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    # 税込経理で、納付する消費税をどの年の経費にするか
    tax_accrued_in: Literal["THIS_YEAR", "NEXT_YEAR"] = "THIS_YEAR"


class YearInput(Input):
    """最初の年分では settings と book_start_date を必須とする。次からは直前の年分を写す。"""

    year: int = Field(ge=2025, le=2100)
    settings: Settings | None = None
    book_start_date: date | None = Field(default=None, strict=False)
    is_opening_year: bool = False

    @model_validator(mode="after")
    def _starts_in_year(self) -> Self:
        if self.book_start_date and self.book_start_date.year != self.year:
            raise ValueError("帳簿の開始日は、その年の日にしてください")
        is_first_day = self.book_start_date in (None, date(self.year, 1, 1))
        if not is_first_day and not self.is_opening_year:
            raise ValueError("開業した年のほかは、帳簿の開始日を 1 月 1 日にしてください")
        return self


class FiscalYear(Output):
    year: int
    state: Literal["OPEN", "CLOSED"]
    book_start_date: date
    is_opening_year: bool
    closed_business_on: date | None
    is_first: bool
    settings: Settings


class FiscalYearList(Output):
    items: list[FiscalYear]


class YearPatch(Input):
    """廃業した日。空にすると、廃業を取り消す。"""

    closed_business_on: date | None = Field(strict=False)
