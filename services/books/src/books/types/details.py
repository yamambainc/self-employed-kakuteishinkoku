"""決算書の内訳の型。"""

from typing import Annotated, Literal

from pydantic import Field
from service_platform.api import Input, Output

from books.types.values import MAX_AMOUNT

Yen = Annotated[int, Field(ge=0, le=MAX_AMOUNT)]
Kind = Literal["WAGE", "RENT", "INTEREST", "PROFESSIONAL_FEE", "BAD_DEBT_ALLOWANCE"]


class WageInput(Input):
    kind: Literal["WAGE"]
    name: str = Field(min_length=1, max_length=60)
    age: int | None = Field(default=None, ge=0, le=150)
    months: int = Field(ge=1, le=12)
    salary_amount: Yen
    bonus_amount: Yen = 0
    withheld_amount: Yen = 0


class RentInput(Input):
    kind: Literal["RENT"]
    partner_id: str
    # 賃借物件
    property: str = Field(min_length=1, max_length=100)
    key_money_amount: Yen = 0
    rent_amount: Yen
    expense_amount: Yen


class InterestInput(Input):
    """金融機関への支払いは入れない。"""

    kind: Literal["INTEREST"]
    partner_id: str
    closing_debt_amount: Yen
    interest_amount: Yen
    expense_amount: Yen


class ProfessionalFeeInput(Input):
    kind: Literal["PROFESSIONAL_FEE"]
    partner_id: str
    account_code: str
    fee_amount: Yen
    expense_amount: Yen
    withheld_amount: Yen = 0


class AllowanceInput(Input):
    kind: Literal["BAD_DEBT_ALLOWANCE"]
    # 個別評価で繰り入れた額
    individual_amount: Yen = 0
    # 一括評価の対象の残高と、繰り入れた額
    collective_base_amount: Yen = 0
    collective_amount: Yen = 0


DetailInput = Annotated[
    WageInput | RentInput | InterestInput | ProfessionalFeeInput | AllowanceInput,
    Field(discriminator="kind"),
]


class Detail(Output):
    id: str
    partner_name: str | None
    detail: DetailInput


class DetailSuggestion(Output):
    """科目と取引先ごとの仕訳の合計から作った案。"""

    kind: Kind
    # 取引先の無い仕訳では空
    partner_id: str | None
    partner_name: str | None
    account_code: str
    account_name: str
    # 支払いの合計と、家事按分などを除いた額
    gross_amount: int
    amount: int


class DetailCheck(Output):
    kind: Kind
    name: str
    # 科目の残高と、内訳の合計
    account_amount: int
    detail_amount: int
    is_valid: bool
    message: str | None


class DetailList(Output):
    items: list[Detail]
    suggestions: list[DetailSuggestion]
    checks: list[DetailCheck]
    # 一括評価の貸倒引当金の、対象の残高に対する限度額
    allowance_limit_amount: int
