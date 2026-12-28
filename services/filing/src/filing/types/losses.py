"""繰越損失の型。"""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output

from filing.domain.income_tax import LossCarryover
from filing.types.documents import DocumentRef
from filing.types.values import MAX_AMOUNT

Kind = Literal[
    "NET_LOSS",
    "VARIABLE_INCOME",
    "DISASTER_ASSET",
    "CASUALTY_LOSS",
    "LISTED_STOCK",
    "FUTURES",
]


class LossInput(Input):
    origin_year: int = Field(ge=2000, le=2100)
    kind: Kind
    origin_return_type: Literal["BLUE", "WHITE"]
    amount: int = Field(ge=1, le=MAX_AMOUNT)


class RegisteredLoss(Output):
    id: str
    origin_year: int
    kind: Kind
    origin_return_type: Literal["BLUE", "WHITE"]
    amount: int
    source: Literal["CALCULATED", "ENTERED"]
    # 確定した年分で差し引いた残り
    remaining_amount: int
    # 差し引ける最後の年分
    last_year: int
    documents: list[DocumentRef]


class LossList(Output):
    items: list[RegisteredLoss]


@dataclass(frozen=True)
class Loss:
    """計算に渡す損失と、それを持つ行。確定していない年分の計算から来たものは、行が無い。"""

    row_id: str | None
    value: LossCarryover
