"""所得税の計算。入力と税マスタだけで結果が決まる。"""

from filing.domain.income_tax.business import BlueCondition, BlueOption, blue_deduction_options
from filing.domain.income_tax.calculate import calculate
from filing.domain.income_tax.errors import Finding, InputError, UnsupportedError
from filing.domain.income_tax.family import listed_family
from filing.domain.income_tax.inputs import (
    Casualty,
    Closing,
    CreditKind,
    Declared,
    Disability,
    ElectronicBooks,
    FamilyMember,
    IncomeKind,
    LossCarryover,
    LossKind,
    Medical,
    OtherIncome,
    Payments,
    PremiumKind,
    Relation,
    ReturnInput,
    ReturnType,
    Taxpayer,
)
from filing.domain.income_tax.result import Gains, IncomeTaxResult
from filing.domain.income_tax.serialize import canonical_json

__all__ = [
    "BlueCondition",
    "BlueOption",
    "Casualty",
    "Closing",
    "CreditKind",
    "Declared",
    "Disability",
    "ElectronicBooks",
    "FamilyMember",
    "Finding",
    "Gains",
    "IncomeKind",
    "IncomeTaxResult",
    "InputError",
    "LossCarryover",
    "LossKind",
    "Medical",
    "OtherIncome",
    "Payments",
    "PremiumKind",
    "Relation",
    "ReturnInput",
    "ReturnType",
    "Taxpayer",
    "UnsupportedError",
    "blue_deduction_options",
    "calculate",
    "canonical_json",
    "listed_family",
]
