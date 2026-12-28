"""決算スナップショットの内容。項目の意味は docs/design/books/snapshot に書く。

金額は円の整数とし、行の残高がふつう出る側を正とする。
"""

from datetime import date
from typing import Annotated, Final, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from closing_contract.report_lines import REPORT_LINES, ReturnType

VERSION: Final = "2.0"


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


class TaxRate(Part):
    """税率。1 万分の 1 を単位とする。"""

    # 国税の率と、地方消費税を合わせた率
    national_rate: int
    total_rate: int


class RateAmount(TaxRate):
    amount: int


class RateTotals(TaxRate):
    """税率ごとの、売上の税額と控除の額。"""

    # 課税資産の譲渡等の対価の額（税抜）と、千円未満を切り捨てた課税標準額
    consideration_amount: int
    base_amount: int
    # 課税標準額に対する消費税額
    tax_amount: int
    # 控除対象仕入税額。負になる分は、控除過大調整税額として正の額にする
    credit_amount: int
    excess_credit_amount: int
    # 返還等対価、貸倒れ、貸倒れの回収に係る税額
    returns_amount: int
    bad_debt_amount: int
    recovery_amount: int
    # みなし仕入率と特例の割合を掛ける、基礎となる消費税額
    credit_basis_amount: int


class TaxTotals(Part):
    """すべての税率の合計と、国税と地方消費税の額。"""

    base_amount: int
    tax_amount: int
    # 控除過大調整税額と、貸倒れの回収に係る税額の合計
    excess_amount: int
    credit_amount: int
    returns_amount: int
    bad_debt_amount: int
    # 中間納付を引く前の額。納付か還付の、どちらかが 0 になる
    national_amount: int
    national_refund_amount: int
    local_amount: int
    local_refund_amount: int
    interim_national_amount: int
    interim_local_amount: int
    # 中間納付を引いた後に納める額と、中間納付のうち戻る額
    national_payable_amount: int
    interim_national_refund_amount: int
    local_payable_amount: int
    interim_local_refund_amount: int


class PurchaseTotals(TaxRate):
    """税率ごとの、課税仕入れの額。"""

    gross_amount: int
    tax_amount: int
    # 適格請求書の無い仕入れの、経過措置の対象
    transitional_gross_amount: int
    transitional_tax_amount: int
    # 免税と課税が切り替わるときの、棚卸資産の調整
    inventory_tax_amount: int
    total_tax_amount: int


class StandardTax(Part):
    """本則課税の、売上の区分と仕入れの額。"""

    # 返品と値引きを引いた後の、税抜の課税売上
    net_sales: list[RateAmount]
    export_sales_amount: int
    exempt_sales_amount: int
    # 課税売上割合の、分子と分母
    taxable_sales_amount: int
    total_sales_amount: int
    purchases: list[PurchaseTotals]


class CategorySales(TaxRate):
    """簡易課税の事業区分ごとの、税抜の課税売上と税額。"""

    category: Annotated[int, Field(ge=1, le=6)]
    sales_amount: int
    tax_amount: int


class DeemedCredit(Part):
    """みなし仕入率の計算式 1 つと、税率ごとの控除額。"""

    # 空なら原則の計算。1 つか 2 つなら、その事業が 75% 以上のときの計算
    categories: list[int]
    credits: list[RateAmount]


class SimplifiedTax(Part):
    """簡易課税の、事業区分ごとの売上と計算式。"""

    net_sales: list[RateAmount]
    export_sales_amount: int
    categories: list[CategorySales]
    # 使える計算式と、そのうち使ったもの
    formulas: list[DeemedCredit]
    chosen: DeemedCredit


class ConsumptionTaxResult(Part):
    """消費税の計算の結果。特例を使う年分では、standard と simplified のどちらも空。"""

    rates: list[RateTotals]
    totals: TaxTotals
    standard: StandardTax | None
    simplified: SimplifiedTax | None


class ConsumptionTax(Part):
    status: Literal["EXEMPT", "CALCULATED", "NOT_CALCULATED"]
    # 計算や判定をしていない理由
    reason: str | None
    # 免税でよいかを判定できたか
    liability_checked: bool
    base_period_sales_amount: int | None
    interim_national_amount: int | None
    interim_local_amount: int | None
    # ここから下は、計算した年分だけが持つ
    method: Literal["STANDARD", "SIMPLIFIED"] | None
    special_code: str | None
    # 中間納付を引く前の年税額と、引いた後の納付額。還付は負
    annual_amount: int | None
    balance_amount: int | None
    result: ConsumptionTaxResult | None
    # 1.x の決算が result の代わりに持つ値。中身を解釈せずに、受け取る側へそのまま渡す。
    # 今の版の決算には書き出さない
    v1_values: dict[str, dict[str, int | str]] = Field(default_factory=dict, exclude=True)


class ClosingContent(Part):
    # 作ったときの版。古い版の内容を今の形に直しても、変えない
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
