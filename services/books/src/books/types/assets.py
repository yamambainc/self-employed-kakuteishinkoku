"""固定資産の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.columns import OPEN_END
from service_platform.tax_rules import RuleUse

from books.types.adjustments import AdjustmentPlan
from books.types.journal import EntryRef, JournalEntry
from books.types.values import MAX_AMOUNT

AssetClassName = Literal[
    "BUILDING",
    "BUILDING_FIXTURES",
    "STRUCTURE",
    "MACHINERY",
    "VEHICLE",
    "TOOLS",
    "INTANGIBLE",
    "DEFERRED",
]
TreatmentName = Literal[
    "EXPENSE",
    "LUMP_SUM_3Y",
    "SMALL_ASSET_SPECIAL",
    "STRAIGHT_LINE",
    "DECLINING_BALANCE",
    "DEFERRED_EQUAL",
    "DEFERRED_OPTIONAL",
]
DisposalKind = Literal["RETIRED", "SOLD", "PRIVATE_USE"]


class UsagePeriod(Input):
    business_num: int = Field(ge=0, le=1_000_000)
    business_den: int = Field(gt=0, le=1_000_000)
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.business_num > self.business_den:
            raise ValueError("事業で使う割合は、100% までにしてください")
        if self.valid_from > self.valid_to:
            raise ValueError("適用期間の終わりが、始まりより前です")
        return self


class OptionalAmount(Input):
    """開業費の、利用者が決めた年分ごとの償却の額。"""

    year: int = Field(ge=1900, le=9999)
    amount: int = Field(ge=0, le=MAX_AMOUNT)


class AssetFields(Input):
    name: str = Field(min_length=1, max_length=100)
    quantity: int = Field(default=1, gt=0, le=1_000_000)
    account_code: str
    asset_class: AssetClassName
    acquired_on: date = Field(strict=False)
    service_started_on: date = Field(strict=False)
    acquisition_amount: int = Field(gt=0, le=MAX_AMOUNT)
    treatment: TreatmentName
    useful_life_years: int | None = Field(default=None, ge=2, le=100)
    useful_life_note: str | None = Field(default=None, max_length=400)
    # 主要な業務でない貸付け用か、使用可能期間が 1 年未満か。少額の資産の処理の判定に使う
    is_rental: bool = False
    is_short_lived: bool = False
    acquisition_entry_id: str | None = None
    # 家事用から転用した資産。転用日までの減価の額を計算し、取得の仕訳を作る
    is_converted: bool = False
    opening_year: int | None = Field(default=None, ge=1900, le=9999)
    opening_book_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    opening_revised_cost_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    # 省くと、使い始めた日から 100% とする
    usages: list[UsagePeriod] = Field(default=[], max_length=50)
    optional_amounts: list[OptionalAmount] = Field(default=[], max_length=50)


class AssetInput(AssetFields):
    pass


class DisposalInput(Input):
    kind: DisposalKind
    disposed_on: date = Field(strict=False)
    # 売却の額。除却では廃材などを売った額、家事への転用では、その時の時価
    proceeds_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 除却で受け取った保険金。消費税の対象にならない
    insurance_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 譲渡にかかった費用
    expense_amount: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    # 代金を受け取り、費用を払った科目
    cash_account_code: str | None = None
    # 売却の額の、事業の分の税区分
    tax_category_code: str = "sale_taxable_standard"

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kind != "RETIRED" and self.insurance_amount:
            raise ValueError("保険金は、除却のときだけ入力できます")
        if self.kind == "PRIVATE_USE":
            if self.expense_amount:
                raise ValueError("家事への転用には、費用がありません")
            return self
        if self.kind == "RETIRED" and self.expense_amount:
            raise ValueError("除却の費用は、経費の仕訳で登録してください")
        received = self.proceeds_amount or self.insurance_amount
        if (received or self.expense_amount) and not self.cash_account_code:
            raise ValueError("代金を受け取った科目を選んでください")
        return self


class CalculationStep(Output):
    """計算の 1 つの段階の、式、入力、結果、根拠の税マスタ。"""

    formula: str
    inputs: dict[str, int | str]
    result: int
    target: str
    rules: list[RuleUse]


class YearDepreciation(Output):
    year: int
    opening_book_amount: int
    months: int
    depreciation_amount: int
    business_num: int
    business_den: int
    expense_amount: int
    closing_book_amount: int
    steps: list[CalculationStep]
    entry: EntryRef | None


class Disposal(Output):
    kind: DisposalKind
    disposed_on: date
    proceeds_amount: int
    insurance_amount: int
    expense_amount: int
    entries: list[EntryRef]


class FixedAsset(AssetFields):
    id: str
    account_name: str
    private_use_reduction_amount: int
    acquisition_entry: EntryRef | None
    # 計上済みの償却
    history: list[YearDepreciation]
    disposal: Disposal | None
    # 締めた年分で償却を計上していて、計算に使う値を変えられない
    is_fixed: bool
    voided_at: str | None


class Schedule(Output):
    """登録する前に示す、償却の予定。"""

    asset: FixedAsset
    years: list[YearDepreciation]


class AssetList(Output):
    items: list[FixedAsset]


class TreatmentOption(Output):
    treatment: TreatmentName
    name: str
    is_available: bool
    # 選べない理由か、選ぶときの注意
    note: str | None


class OptionList(Output):
    items: list[TreatmentOption]
    # 使い始めた年分の、特例の限度額と、使った額
    special_limit_amount: int
    special_used_amount: int


class DepreciationItem(Output):
    asset: FixedAsset
    result: YearDepreciation


class AccountCheck(Output):
    """台帳の期末の未償却残高と、科目の残高の比べ。"""

    account_code: str
    account_name: str
    register_amount: int
    ledger_amount: int


class DepreciationReport(Output):
    plan: AdjustmentPlan
    items: list[DepreciationItem]
    accounts: list[AccountCheck]
    special_limit_amount: int
    special_used_amount: int


class UnregisteredEntry(Output):
    """固定資産の科目を増やしたのに、台帳に無い取得。"""

    entry: JournalEntry
    account_code: str
    account_name: str
    amount: int


class UnregisteredList(Output):
    items: list[UnregisteredEntry]
