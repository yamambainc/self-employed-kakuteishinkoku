"""減価償却。固定資産 1 つの、1 つの年分の償却費と必要経費を求める。

入力と税マスタだけで結果が決まる。データベースにもファイルにも時刻にも触れない。
"""

from books.domain.depreciation.calculate import calculate_year, schedule
from books.domain.depreciation.eligibility import (
    available_treatments,
    judgement_amount,
    special_limit,
    special_total,
)
from books.domain.depreciation.model import (
    Asset,
    AssetClass,
    DepreciationInputError,
    Disposal,
    PreviousResult,
    PreviousYear,
    Rules,
    Treatment,
    Usage,
    YearResult,
)
from books.domain.depreciation.private_use import private_use_reduction
from books.domain.depreciation.retirement import RetirementLoss, retirement_loss

__all__ = [
    "Asset",
    "AssetClass",
    "DepreciationInputError",
    "Disposal",
    "PreviousResult",
    "PreviousYear",
    "RetirementLoss",
    "Rules",
    "Treatment",
    "Usage",
    "YearResult",
    "available_treatments",
    "calculate_year",
    "judgement_amount",
    "private_use_reduction",
    "retirement_loss",
    "schedule",
    "special_limit",
    "special_total",
]
