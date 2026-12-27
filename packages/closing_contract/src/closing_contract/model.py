"""決算スナップショットの内容。項目の意味は docs/design/books/snapshot に書く。

金額は円の整数とし、行の残高がふつう出る側を正とする。
"""

from datetime import date
from typing import Annotated, Final, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from closing_contract.report_lines import REPORT_LINES, ReturnType

VERSION: Final = "1.1"


def _known_line(value: str) -> str:
    if value not in REPORT_LINES:
        raise ValueError("決算書の行の一覧に無い名前です")
    return value


class Part(BaseModel):
    """作る側の誤りを見つけるため、知らない項目と、型の違う値を拒否する。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


Day = Annotated[date, Field(strict=False)]
LineCode = Annotated[str, AfterValidator(_known_line)]


class Period(Part):
    """事業の期間。年の途中の開業日と廃業日があれば、その日。"""

    start: Day
    end: Day
    is_opened: bool
    is_closed: bool


class Settings(Part):
    return_type: ReturnType
    # 帳簿に無い課税売上げの確認の答え。未回答なら空
    other_taxable_sales: Literal["NONE", "EXISTS"] | None
    consumption_tax_method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]
    consumption_tax_special_code: str | None
    taxable_from: Day | None
    tax_accounting: Literal["INCLUDED", "EXCLUDED"]
    invoice_registration_no: str | None
    invoice_registered_on: Day | None


class Bookkeeping(Part):
    is_double_entry: bool
    first_posted_at: str | None
    last_posted_at: str | None


class RuleUse(Part):
    """計算に使った税マスタの値と出典。"""

    code: str
    valid_from: Day
    valid_to: Day
    values: dict[str, int | str]
    source_title: str
    source_url: str


class TraceStep(Part):
    formula: str
    inputs: dict[str, int | str]
    result: int
    target: str
    # tax_rules の何番目か
    rules: list[int]


class Trace(Part):
    """1 つの計算の、段階ごとの根拠。"""

    kind: Literal["DEPRECIATION", "CONSUMPTION_TAX"]
    # 償却では、depreciation の何番目か
    index: int | None
    steps: list[TraceStep]


# 損益と貸借


class ExtraAccount(Part):
    """追加用の行に入る、利用者が追加した科目。並び順に置く。"""

    name: str
    amount: int


class StatementRow(Part):
    report_line: LineCode
    amount: int
    accounts: list[ExtraAccount]


class MonthlyRow(Part):
    month: Annotated[int, Field(ge=1, le=12)]
    sales_amount: int
    purchases_amount: int


class IncomeStatement(Part):
    rows: list[StatementRow]
    income_before_deductions_amount: int
    # 12 か月分
    monthly: list[MonthlyRow]
    # 売上と仕入のうち、軽減税率の対象
    reduced_rate_sales_amount: int
    reduced_rate_purchases_amount: int


class BalanceAccount(Part):
    name: str
    opening_amount: int
    closing_amount: int


class BalanceRow(Part):
    report_line: LineCode
    opening_amount: int
    closing_amount: int
    accounts: list[BalanceAccount]


class BalanceSheet(Part):
    rows: list[BalanceRow]
    # その年の損益
    income_amount: int


# 内訳


class Partner(Part):
    name: str
    address: str | None
    registration_no: str | None
    corporate_number: str | None


class PartnerAmount(Part):
    """partner が空の行は、取引先の無い仕訳の合計。"""

    partner: Partner | None
    amount: int


class DepreciationRow(Part):
    name: str
    quantity: int
    asset_class: str
    treatment: str
    acquired_on: Day
    service_started_on: Day
    acquisition_amount: int
    base_amount: int
    useful_life_years: int | None
    rate_num: int | None
    rate_den: int | None
    # 改定償却率を使った年分の、改定取得価額
    revised_cost_amount: int | None
    guarantee_amount: int | None
    months: int
    depreciation_amount: int
    business_num: int
    business_den: int
    expense_amount: int
    closing_book_amount: int
    disposed_on: Day | None
    is_converted: bool


class WageRow(Part):
    name: str
    age: int | None
    months: int
    salary_amount: int
    bonus_amount: int
    withheld_amount: int


class RentRow(Part):
    partner: Partner
    property: str
    # 権利金と更新料
    key_money_amount: int
    rent_amount: int
    expense_amount: int


class InterestRow(Part):
    partner: Partner
    closing_debt_amount: int
    interest_amount: int
    expense_amount: int


class ProfessionalFeeRow(Part):
    partner: Partner
    fee_amount: int
    expense_amount: int
    withheld_amount: int


class BadDebtAllowance(Part):
    individual_amount: int
    # 一括評価の対象の残高、限度額、繰り入れた額
    collective_base_amount: int
    collective_limit_amount: int
    collective_amount: int


class Breakdowns(Part):
    sales_by_partner: list[PartnerAmount]
    purchases_by_partner: list[PartnerAmount]
    depreciation: list[DepreciationRow]
    wages: list[WageRow]
    rents: list[RentRow]
    interests: list[InterestRow]
    professional_fees: list[ProfessionalFeeRow]
    bad_debt_allowance: BadDebtAllowance | None


# 税


class Withholding(Part):
    # 取引先の ID。版が変わっても同じ取引先を指す
    partner_ref: str
    partner: Partner
    revenue_amount: int
    withheld_amount: int
    unreceived_amount: int


class AssetDisposal(Part):
    """譲渡所得になる資産の売却。額は、家事の分を含む資産全体の額。"""

    name: str
    asset_class: str
    acquired_on: Day
    service_started_on: Day
    disposed_on: Day
    acquisition_amount: int
    book_amount: int
    proceeds_amount: int
    expense_amount: int
    business_num: int
    business_den: int


class ConsumptionTax(Part):
    status: Literal["EXEMPT", "CALCULATED", "NOT_CALCULATED"]
    # 計算や判定をしていない理由
    reason: str | None
    # 免税でよいかを判定できたか
    liability_checked: bool
    base_period_sales_amount: int | None
    interim_national_amount: int | None
    interim_local_amount: int | None
    # 1.1 から。計算した年分だけが持つ
    form: Literal["GENERAL", "SIMPLIFIED"] | None = None
    special_code: str | None = None
    # 中間納付を引く前の年税額と、引いた後の納付額。還付は負
    annual_amount: int | None = None
    balance_amount: int | None = None
    # 帳票の ID とページごとの、欄の項目コードと値。様式が定まっていない年分では空
    values: dict[str, dict[str, int | str]] = Field(default_factory=dict)


class ClosingContent(Part):
    contract_version: str
    year: int
    kind: Literal["FINAL", "TRIAL"]
    period: Period
    settings: Settings
    bookkeeping: Bookkeeping
    income_statement: IncomeStatement
    balance_sheet: BalanceSheet
    breakdowns: Breakdowns
    withholdings: list[Withholding]
    asset_disposals: list[AssetDisposal]
    consumption_tax: ConsumptionTax
    tax_rules: list[RuleUse]
    traces: list[Trace]
