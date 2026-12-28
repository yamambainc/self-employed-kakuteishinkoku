"""消費税。課税事業者の年分の納付税額と、精算の仕訳を求める。

集計済みの行と税マスタだけで結果が決まる。データベースにもファイルにも時刻にも触れない。
"""

from books.domain.consumption_tax.calculate import calculate
from books.domain.consumption_tax.compare import Choice, compare
from books.domain.consumption_tax.entries import (
    SettlementLine,
    SplitLine,
    settlement_entry,
    split_line,
)
from books.domain.consumption_tax.liability import (
    Liability,
    LiabilityInput,
    LiabilityReason,
    can_use_simplified,
    can_use_special,
    judge_liability,
    special_code,
)
from books.domain.consumption_tax.lines import taxable_sales
from books.domain.consumption_tax.model import (
    Answer,
    ConsumptionTaxInputError,
    InventoryAdjustment,
    Method,
    Period,
    Rate,
    RateKind,
    Rules,
    SimplifiedDetail,
    SpecialDetail,
    StandardDetail,
    Stopped,
    StopReason,
    TaxInput,
    TaxLine,
    TaxResult,
    Totals,
)
from books.domain.consumption_tax.settings import (
    MethodSetting,
    Recommendation,
    SettingProblem,
    find_setting_problems,
    is_registered_in,
    recommend,
)

__all__ = [
    "Answer",
    "Choice",
    "ConsumptionTaxInputError",
    "InventoryAdjustment",
    "Liability",
    "LiabilityInput",
    "LiabilityReason",
    "Method",
    "MethodSetting",
    "Period",
    "Rate",
    "RateKind",
    "Recommendation",
    "Rules",
    "SettingProblem",
    "SettlementLine",
    "SimplifiedDetail",
    "SpecialDetail",
    "SplitLine",
    "StandardDetail",
    "StopReason",
    "Stopped",
    "TaxInput",
    "TaxLine",
    "TaxResult",
    "Totals",
    "calculate",
    "can_use_simplified",
    "can_use_special",
    "compare",
    "find_setting_problems",
    "is_registered_in",
    "judge_liability",
    "recommend",
    "settlement_entry",
    "special_code",
    "split_line",
    "taxable_sales",
]
