"""税マスタの種類。引く日付の型を種類ごとに決める。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from taxrules.basis import AcquisitionDate, Basis, PaymentDate, TaxYear, TransactionDate


@dataclass(frozen=True)
class RuleCode[B: Basis]:
    code: str
    basis: type[B]

    def check(self, on: Basis) -> None:
        """型の検査を通らない呼び出しでも、違う種類の日付を拒否する。"""
        if type(on) is not self.basis:
            raise TypeError(f"{self.code} は {self.basis.__name__} で引く: {type(on).__name__}")


RULES: dict[str, RuleCode[Any]] = {}


def _define[B: Basis](code: str, basis: type[B]) -> RuleCode[B]:
    rule = RuleCode(code, basis)
    RULES[code] = rule
    return rule


# 消費税：取引日で引く
CONSUMPTION_TAX_RATE = _define("consumption_tax_rate", TransactionDate)
TRANSITIONAL_CREDIT_RATIO = _define("transitional_credit_ratio", TransactionDate)
SMALL_PURCHASE_LIMIT = _define("small_purchase_limit", TransactionDate)
LEDGER_ONLY_PURCHASE_LIMIT = _define("ledger_only_purchase_limit", TransactionDate)
REDUCED_FOOD_DEEMED_PURCHASE_RATIO = _define("reduced_food_deemed_purchase_ratio", TransactionDate)

# 消費税：年分で引く
CONSUMPTION_TAX_LIABILITY_LIMIT = _define("consumption_tax_liability_limit", TaxYear)
SIMPLIFIED_TAX_SALES_LIMIT = _define("simplified_tax_sales_limit", TaxYear)
DEEMED_PURCHASE_RATIO = _define("deemed_purchase_ratio", TaxYear)
CONSUMPTION_TAX_SPECIAL_RATIO = _define("consumption_tax_special_ratio", TaxYear)
FULL_INPUT_CREDIT_CONDITION = _define("full_input_credit_condition", TaxYear)
TRANSITIONAL_CREDIT_PARTNER_LIMIT = _define("transitional_credit_partner_limit", TaxYear)
CONSUMPTION_TAX_BASE_ROUNDING = _define("consumption_tax_base_rounding", TaxYear)
CONSUMPTION_TAX_AMOUNT_ROUNDING = _define("consumption_tax_amount_rounding", TaxYear)
CONSUMPTION_TAX_PAYMENT_ROUNDING = _define("consumption_tax_payment_rounding", TaxYear)
CONSUMPTION_TAX_REFUND_ROUNDING = _define("consumption_tax_refund_rounding", TaxYear)
LOCAL_CONSUMPTION_TAX_RATIO = _define("local_consumption_tax_ratio", TaxYear)

# 減価償却：取得日で引く
STRAIGHT_LINE_RATE = _define("straight_line_rate", AcquisitionDate)
DECLINING_BALANCE_RATE = _define("declining_balance_rate", AcquisitionDate)
OLD_STRAIGHT_LINE_RATE = _define("old_straight_line_rate", AcquisitionDate)
DEPRECIATION_METHOD = _define("depreciation_method", AcquisitionDate)
DEPRECIATION_FINAL_BOOK_AMOUNT = _define("depreciation_final_book_amount", AcquisitionDate)
SMALL_ASSET_LIMIT = _define("small_asset_limit", AcquisitionDate)
SMALL_ASSET_SPECIAL_LIMIT = _define("small_asset_special_limit", AcquisitionDate)
LUMP_SUM_ASSET_RATIO = _define("lump_sum_asset_ratio", AcquisitionDate)
USED_ASSET_LIFE = _define("used_asset_life", AcquisitionDate)
PRIVATE_USE_REDUCTION = _define("private_use_reduction", AcquisitionDate)
DEFERRED_ASSET_MONTHS = _define("deferred_asset_months", AcquisitionDate)

# 事業所得：年分で引く
BAD_DEBT_ALLOWANCE_RATIO = _define("bad_debt_allowance_ratio", TaxYear)
BLUE_SPECIAL_DEDUCTION = _define("blue_special_deduction", TaxYear)
SIMPLE_BOOKKEEPING_REVENUE_LIMIT = _define("simple_bookkeeping_revenue_limit", TaxYear)
FAMILY_EMPLOYEE_DEDUCTION = _define("family_employee_deduction", TaxYear)

# 事業以外の所得：年分で引く
SALARY_INCOME = _define("salary_income", TaxYear)
SALARY_INCOME_ADJUSTMENT = _define("salary_income_adjustment", TaxYear)
PUBLIC_PENSION_INCOME = _define("public_pension_income", TaxYear)
PUBLIC_PENSION_INCOME_ADDITION = _define("public_pension_income_addition", TaxYear)
SPECIAL_INCOME_DEDUCTION = _define("special_income_deduction", TaxYear)
HALF_TAXATION_RATIO = _define("half_taxation_ratio", TaxYear)
LOSS_CARRYOVER_YEARS = _define("loss_carryover_years", TaxYear)

# 所得控除：年分で引く
BASIC_DEDUCTION = _define("basic_deduction", TaxYear)
DEPENDENT_INCOME_LIMIT = _define("dependent_income_limit", TaxYear)
SPOUSE_DEDUCTION_TAXPAYER_LIMIT = _define("spouse_deduction_taxpayer_limit", TaxYear)
SPOUSE_DEDUCTION = _define("spouse_deduction", TaxYear)
DEPENDENT_DEDUCTION = _define("dependent_deduction", TaxYear)
SPECIFIC_RELATIVE_DEDUCTION = _define("specific_relative_deduction", TaxYear)
PERSONAL_DEDUCTION = _define("personal_deduction", TaxYear)
PERSONAL_DEDUCTION_INCOME_LIMIT = _define("personal_deduction_income_limit", TaxYear)
LIFE_INSURANCE_DEDUCTION = _define("life_insurance_deduction", TaxYear)
LIFE_INSURANCE_DEDUCTION_LIMIT = _define("life_insurance_deduction_limit", TaxYear)
EARTHQUAKE_INSURANCE_DEDUCTION = _define("earthquake_insurance_deduction", TaxYear)
EARTHQUAKE_INSURANCE_DEDUCTION_LIMIT = _define("earthquake_insurance_deduction_limit", TaxYear)
MEDICAL_EXPENSE_DEDUCTION = _define("medical_expense_deduction", TaxYear)
SELF_MEDICATION_DEDUCTION = _define("self_medication_deduction", TaxYear)
DONATION_DEDUCTION = _define("donation_deduction", TaxYear)
CASUALTY_LOSS_DEDUCTION = _define("casualty_loss_deduction", TaxYear)

# 所得税の税額：年分で引く
TAXABLE_INCOME_ROUNDING = _define("taxable_income_rounding", TaxYear)
INCOME_TAX_RATE = _define("income_tax_rate", TaxYear)
SEPARATE_INCOME_TAX_RATE = _define("separate_income_tax_rate", TaxYear)
DIVIDEND_CREDIT_RATIO = _define("dividend_credit_ratio", TaxYear)
RECONSTRUCTION_INCOME_TAX_RATE = _define("reconstruction_income_tax_rate", TaxYear)
DEFENSE_INCOME_TAX_RATE = _define("defense_income_tax_rate", TaxYear)
HIGH_INCOME_TAX_LIMIT = _define("high_income_tax_limit", TaxYear)
INCOME_TAX_PAYMENT_ROUNDING = _define("income_tax_payment_rounding", TaxYear)

# 源泉徴収：支払日で引く
WITHHOLDING_TAX = _define("withholding_tax", PaymentDate)
