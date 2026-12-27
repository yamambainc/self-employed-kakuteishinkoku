"""所得税の計算。入力と税マスタだけで結果が決まる。"""

from filing.domain.income_tax.calculate import calculate
from filing.domain.income_tax.errors import InputError, UnsupportedError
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
from filing.domain.income_tax.result import IncomeTaxResult

__all__ = [
    "Casualty",
    "Closing",
    "CreditKind",
    "Declared",
    "Disability",
    "ElectronicBooks",
    "FamilyMember",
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
    "calculate",
]
