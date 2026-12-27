"""申告の計算に使う税マスタ。"""

from dataclasses import dataclass

import taxrules
from sqlalchemy import Connection
from taxrules import Basis, RuleCode, RuleSet, codes

# このサービスが使う種類。ここに無い種類は取り込まない
CODES = (
    codes.BLUE_SPECIAL_DEDUCTION,
    codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT,
    codes.FAMILY_EMPLOYEE_DEDUCTION,
    codes.SALARY_INCOME,
    codes.SALARY_INCOME_ADJUSTMENT,
    codes.PUBLIC_PENSION_INCOME,
    codes.PUBLIC_PENSION_INCOME_ADDITION,
    codes.SPECIAL_INCOME_DEDUCTION,
    codes.HALF_TAXATION_RATIO,
    codes.LOSS_CARRYOVER_YEARS,
    codes.BASIC_DEDUCTION,
    codes.DEPENDENT_INCOME_LIMIT,
    codes.SPOUSE_DEDUCTION_TAXPAYER_LIMIT,
    codes.SPOUSE_DEDUCTION,
    codes.DEPENDENT_DEDUCTION,
    codes.SPECIFIC_RELATIVE_DEDUCTION,
    codes.PERSONAL_DEDUCTION,
    codes.PERSONAL_DEDUCTION_INCOME_LIMIT,
    codes.LIFE_INSURANCE_DEDUCTION,
    codes.LIFE_INSURANCE_DEDUCTION_LIMIT,
    codes.EARTHQUAKE_INSURANCE_DEDUCTION,
    codes.EARTHQUAKE_INSURANCE_DEDUCTION_LIMIT,
    codes.MEDICAL_EXPENSE_DEDUCTION,
    codes.SELF_MEDICATION_DEDUCTION,
    codes.DONATION_DEDUCTION,
    codes.CASUALTY_LOSS_DEDUCTION,
    codes.TAXABLE_INCOME_ROUNDING,
    codes.INCOME_TAX_RATE,
    codes.SEPARATE_INCOME_TAX_RATE,
    codes.DIVIDEND_CREDIT_RATIO,
    codes.RECONSTRUCTION_INCOME_TAX_RATE,
    codes.DEFENSE_INCOME_TAX_RATE,
    codes.HIGH_INCOME_TAX_LIMIT,
    codes.INCOME_TAX_PAYMENT_ROUNDING,
)


@dataclass(frozen=True)
class DatabaseRules:
    """計算に渡す、データベースの税マスタ。"""

    connection: Connection

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet:
        return taxrules.find(self.connection, code, on)

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None:
        return taxrules.find_optional(self.connection, code, on)


def load(connection: Connection) -> None:
    taxrules.load(connection, CODES)
