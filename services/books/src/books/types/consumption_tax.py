"""消費税の型。"""

from datetime import date
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.tax_rules import RuleUse

from books.domain import consumption_tax as tax
from books.types.values import MAX_AMOUNT


class InventoryInput(Input):
    # OPENING は、課税事業者になった日の前日の在庫。CLOSING は、翌年に免税になる年の期末の在庫
    kind: Literal["OPENING", "CLOSING"]
    description: str = Field(min_length=1, max_length=100)
    # 税込の取得費用
    cost_amount: int = Field(gt=0, le=MAX_AMOUNT)
    rate_kind: tax.RateKind
    purchased_on: date = Field(strict=False)
    # インボイスの無い仕入れか
    is_transitional: bool = False


class InventoryItem(InventoryInput):
    id: str


class InventoryList(Output):
    items: list[InventoryItem]


class TaxStep(Output):
    formula: str
    inputs: dict[str, int | str]
    result: int
    rules: list[RuleUse]


class TaxTotals(Output):
    base_amount: int
    output_tax_amount: int
    deduction_amount: int
    national_amount: int
    local_amount: int
    # 中間納付を引く前の年税額。還付は負
    annual_amount: int
    interim_amount: int
    # 納める額。還付は負
    balance_amount: int


class MethodChoice(Output):
    method: Literal["STANDARD", "SIMPLIFIED"]
    is_special: bool
    # 選べるか。金額が足りず判定できなければ空
    is_available: bool | None
    annual_amount: int | None
    reasons: list[str]
    is_current: bool


class ConsumptionTax(Output):
    year: int
    status: Literal["EXEMPT", "CALCULATED", "NOT_CALCULATED"]
    # 計算できないか、止めている理由
    reasons: list[str]
    # 計算を止めていて、精算の仕訳を利用者が登録するか
    is_stopped: bool
    totals: TaxTotals | None
    steps: list[TaxStep]
    choices: list[MethodChoice]
    base_period_sales_amount: int | None
    specified_period_sales_amount: int | None
    is_taxable: bool | None
    findings: list[str]
    # 税務署に確かめる点
    notices: list[str]
    # 帳簿の中間納付の額
    interim_paid_amount: int


class TaxOptions(Output):
    # 免税だった人が、インボイスの登録で課税事業者になったときの特例
    special_codes: list[str]


class TaxStatusQuery(Input):
    """納税義務の判定に使う、利用者の答え。"""

    year: int = Field(ge=2025, le=2100, strict=False)
    # 適格請求書発行事業者の登録
    is_registered: bool = Field(default=False, strict=False)
    registered_on: date | None = Field(default=None, strict=False)
    has_taxable_election: bool = Field(default=False, strict=False)
    has_simplified_notice: bool = Field(default=False, strict=False)
    is_exemption_restricted: bool = Field(default=False, strict=False)
    base_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT, strict=False)
    specified_period_sales_amount: int | None = Field(
        default=None, ge=0, le=MAX_AMOUNT, strict=False
    )
    specified_period_salary_amount: int | None = Field(
        default=None, ge=0, le=MAX_AMOUNT, strict=False
    )


class TaxStatus(Output):
    # 課税事業者か。金額が足りず、判定できなければ空
    is_taxable: bool | None
    # 課税事業者になる理由
    reasons: list[str]
    # 答えに合う設定。判定できなければ空
    consumption_tax_method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"] | None
    taxable_from: date | None
    # その年分の特例。使えなければ空
    special_code: str | None
    # 特例を使えるか。過去の売上が足りず、判定できなければ空
    is_special_available: bool | None
    # 判定に足りない、過去の売上
    missing: list[Literal["BASE_PERIOD_SALES", "SPECIFIED_PERIOD_SALES"]]
    # 過去の課税売上高の境界額。超えると課税事業者になる
    sales_limit_amount: int
