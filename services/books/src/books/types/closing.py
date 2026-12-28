"""締めと決算スナップショットの型。"""

from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.checks import CheckItem


class ClosingCheck(Output):
    year: int
    can_close: bool
    items: list[CheckItem]


class CloseInput(Input):
    pass


class ReopenInput(Input):
    reason: str = Field(min_length=1, max_length=200)


class SnapshotInfo(Output):
    # TRIAL では、id、revision、created_at を空にする
    id: str | None
    year: int
    kind: Literal["FINAL", "TRIAL"]
    revision: int | None
    contract_version: str
    content_sha256: str
    created_at: str | None
    withdrawn_at: str | None
    # 控除前の所得
    income_before_deductions_amount: int


class SavedLedger(Output):
    name: str
    format: Literal["pdf", "csv"]
    document_id: str


class SnapshotVersion(SnapshotInfo):
    # 締めを解除した理由
    withdrawn_reason: str | None
    ledgers: list[SavedLedger]


class ConsumptionTaxItem(Output):
    """申告に渡す値の 1 つ。使った計算式などは、金額でなく文になる。"""

    name: str
    closed: int | str
    current: int | str


class ConsumptionTaxDifference(Output):
    """締めた決算と、今の計算の違い。"""

    # 1 年分の税額。同じでも、items のどれかは違う
    closed_annual_amount: int
    current_annual_amount: int
    items: list[ConsumptionTaxItem]


class SnapshotList(Output):
    items: list[SnapshotVersion]
    # 締めた後に、源泉徴収された額が決算と変わった
    withholding_difference_amount: int
    # 締めた後に、消費税の計算が変わった。申告に渡す値がすべて同じなら空
    consumption_tax_difference: ConsumptionTaxDifference | None


class TrialSnapshot(SnapshotInfo):
    # 計算の結果を登録したものとみなした仕訳と、残っている作業
    trial_notes: list[str]


class CloseResult(Output):
    snapshot: SnapshotInfo


class ReopenResult(Output):
    year: int
    message: str


class SettingsCheck(Output):
    """年分の設定が、税制の条件や、登録済みのものと合うか。"""

    year: int
    # 合わないものと、判定できないもの。無ければ空
    items: list[CheckItem]
    # 直す仕訳の数
    mismatched_entry_count: int
