"""申告の確定の型。"""

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.checks import CheckItem

from filing.types.closings import Status
from filing.types.values import ReasonInput
from filing.types.years import FilingYear


class FinalizationCheck(Output):
    year: int
    can_finalize: bool
    items: list[CheckItem]
    # 利用者が確認すれば、確定できるもの
    acknowledgements: list[CheckItem]


class FinalizeInput(Input):
    # 確認した acknowledgements の code
    acknowledged: list[str] = Field(default=[], max_length=10)


class UnfinalizeInput(ReasonInput):
    pass


class FinalizeResult(Output):
    filing_year: FilingYear


class Statuses(Output):
    """決算サービスに問い合わせた、照合の結果。"""

    current: Status
    # 前の年分。無ければ空
    previous: Status | None
