"""計算の入力と結果。画面に示す形も含む。"""

import hashlib
from dataclasses import dataclass
from typing import Literal

import closing_contract as contract
from service_platform.api import Output
from service_platform.tax_rules import RuleUse

from filing.domain import income_tax as tax
from filing.types.closings import ImportedClosing
from filing.types.inputs import Inputs
from filing.types.losses import Kind, Loss
from filing.types.years import YearSettings


@dataclass(frozen=True)
class Calculated:
    """1 つの年分の、計算の入力と結果。書類もここから作る。"""

    year: int
    settings: YearSettings
    closing: ImportedClosing
    content: contract.ClosingContent
    inputs: Inputs
    losses: list[Loss]
    data: tax.ReturnInput
    result: tax.IncomeTaxResult
    # 第二表に書く家族の、data.family の中の番号
    dependents: frozenset[int]
    # 控除の額も持つ
    specific_relatives: dict[int, int]

    @property
    def input_json(self) -> str:
        """計算と書類に使う、決算のほかの入力。"""
        i = self.inputs
        return tax.canonical_json(
            {
                "calculation": self.data,
                "settings": self.settings.model_dump(mode="json"),
                "taxpayer": i.taxpayer.model_dump(mode="json") if i.taxpayer else None,
                "business": i.business.model_dump(mode="json"),
                "other_incomes": [x.model_dump(mode="json") for x in i.other_incomes],
                "deductions": [x.model_dump(mode="json") for x in i.deductions],
                "family": [x.model_dump(mode="json") for x in i.family],
            }
        )

    @property
    def result_json(self) -> str:
        return tax.canonical_json(self.result)

    @property
    def input_hash(self) -> str:
        """決算、入力、結果のハッシュ。結果に税マスタの値が入るので、税マスタの変更でも変わる。"""
        digest = hashlib.sha256(self.closing.content_sha256.encode())
        for part in (self.input_json, self.result_json):
            digest.update(hashlib.sha256(part.encode()).digest())
        return digest.hexdigest()


# 画面に示す形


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
