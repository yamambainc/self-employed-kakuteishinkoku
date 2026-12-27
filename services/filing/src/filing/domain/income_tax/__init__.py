"""所得税の計算。入力と税マスタだけで結果が決まる。"""

from filing.domain.income_tax.calculate import calculate
from filing.domain.income_tax.errors import InputError, UnsupportedError
from filing.domain.income_tax.filing_date import filing_due_on, is_filed_on_time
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
    Sent,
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
    "Sent",
    "Taxpayer",
    "UnsupportedError",
    "calculate",
    "filing_due_on",
    "is_filed_on_time",
]
