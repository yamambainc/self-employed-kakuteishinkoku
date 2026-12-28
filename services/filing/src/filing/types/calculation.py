"""計算の結果を示す型。"""

from typing import Literal

from service_platform.api import Output
from service_platform.tax_rules import RuleUse

from filing.types.closings import ImportedClosing
from filing.types.losses import Kind


class CalculationStep(Output):
    formula: str
    inputs: dict[str, int | str]
    result: int
    rules: list[RuleUse]


class CalculationRow(Output):
    code: str
    name: str
    # 引く額は負にする
    amount: int
    is_total: bool
    # 内訳の行か。合計の行の前に置く
    is_detail: bool
    steps: list[CalculationStep]


class Premise(Output):
    """青色申告特別控除の上限額の条件。"""

    name: str
    status: Literal["MET", "MISSING", "PREMISE"]
    # 足りない条件をすべて満たしたときの上限額
    limit_amount: int | None


class LossLeft(Output):
    origin_year: int
    kind: Kind
    amount: int


class FilingNotice(Output):
    code: str
    message: str


class Calculation(Output):
    closing: ImportedClosing
    input_hash: str
    rows: list[CalculationRow]
    # 納める税金は正、還付される税金は負
    balance_amount: int
    blue_deduction_conditions: list[Premise]
    # 翌年に繰り越す損失
    losses_carried_forward: list[LossLeft]
    # 所得税の書類を出力できない理由。金額は計算できている
    filing_blocked: list[FilingNotice]
    # 計算は止めないが、確かめてもらうこと
    confirmations: list[FilingNotice]
