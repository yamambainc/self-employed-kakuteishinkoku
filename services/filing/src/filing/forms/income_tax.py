"""所得税の書類の欄に入れる値。

様式の定義の value と rows が、ここで作る名前を点で区切って指す。.xtx、転記の一覧、控えで、同じ値を使う。
"""

from datetime import date
from typing import Any

from filing.forms.heading import heading
from filing.forms.statement import balance_sheet, breakdowns, income_statement
from filing.forms.tax_return import tax_return
from filing.forms.values import flag
from filing.types.calculation import Calculated


def build(calculated: Calculated) -> dict[str, Any]:
    content, period = calculated.content, calculated.content.period
    return {
        **heading(calculated.inputs, is_refund=bool(calculated.result.settlement.refundable)),
        "period": {
            "start": period.start,
            "end": period.end,
            "next_january": date(calculated.year + 1, 1, 1),
            "closed": flag(period.is_closed),
            "closed_on": period.end if period.is_closed else None,
        },
        **income_statement(calculated),
        **balance_sheet(content),
        **breakdowns(calculated),
        **tax_return(calculated),
    }
