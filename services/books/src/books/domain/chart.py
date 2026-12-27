"""最初に登録する勘定科目と税区分。"""

from typing import Final, NamedTuple

from closing_contract import REPORT_LINES, Category

STANDARD = "purchase_taxable_standard"
PURCHASE_EXEMPT = "purchase_exempt"
PURCHASE_OUT = "purchase_out_of_scope"
SALE = "sale_taxable_standard"
SALE_OUT = "sale_out_of_scope"


class Account(NamedTuple):
    code: str
    name: str
    report_line: str
    default_tax_category: str | None = None
    system_role: str | None = None

    @property
    def category(self) -> Category:
        return REPORT_LINES[self.report_line].category


ACCOUNTS: Final = (
    Account("cash", "現金", "CASH"),
    Account("checking_deposit", "当座預金", "CHECKING_DEPOSIT"),
    Account("time_deposit", "定期預金", "TIME_DEPOSIT"),
    Account("ordinary_deposit", "普通預金", "OTHER_DEPOSIT"),
    Account("notes_receivable", "受取手形", "NOTES_RECEIVABLE"),
    Account("accounts_receivable", "売掛金", "ACCOUNTS_RECEIVABLE", None, "RECEIVABLE"),
    Account("securities", "有価証券", "SECURITIES"),
    Account("inventory", "棚卸資産", "INVENTORY"),
    Account("prepayments", "前払金", "PREPAYMENTS"),
    Account("loans_receivable", "貸付金", "LOANS_RECEIVABLE"),
    Account("buildings", "建物", "BUILDINGS", STANDARD),
    Account("building_equipment", "建物附属設備", "BUILDING_EQUIPMENT", STANDARD),
    Account("machinery", "機械装置", "MACHINERY", STANDARD),
    Account("vehicles", "車両運搬具", "VEHICLES", STANDARD),
    Account("tools", "工具器具備品", "TOOLS", STANDARD),
    Account("land", "土地", "LAND", PURCHASE_EXEMPT),
    Account("prepaid_expenses", "前払費用", "ASSET_EXTRA"),
    Account("startup_costs", "開業費", "ASSET_EXTRA", STANDARD),
    Account("transfer_clearing", "資金移動中", "ASSET_EXTRA", None, "TRANSFER_CLEARING"),
    Account("input_tax", "仮払消費税", "ASSET_EXTRA", None, "INPUT_TAX"),
    Account("interim_tax_asset", "仮払金（中間納付）", "ASSET_EXTRA", None, "INTERIM_TAX_ASSET"),
    Account("other_receivables", "未収入金", "ASSET_EXTRA"),
    Account("notes_payable", "支払手形", "NOTES_PAYABLE"),
    Account("accounts_payable", "買掛金", "ACCOUNTS_PAYABLE"),
    Account("borrowings", "借入金", "BORROWINGS"),
    Account("accrued_liabilities", "未払金", "ACCRUED_LIABILITIES"),
    Account("advances_received", "前受金", "ADVANCES_RECEIVED"),
    Account("deposits_received", "預り金", "DEPOSITS_RECEIVED"),
    Account("bad_debt_allowance", "貸倒引当金", "BAD_DEBT_ALLOWANCE"),
    Account("output_tax", "仮受消費税", "LIABILITY_EXTRA", None, "OUTPUT_TAX"),
    Account("tax_payable", "未払消費税", "LIABILITY_EXTRA", None, "TAX_PAYABLE"),
    Account("owner_draw", "事業主貸", "OWNER_DRAW", None, "OWNER_DRAW"),
    Account(
        "owner_draw_withholding",
        "事業主貸（源泉所得税）",
        "OWNER_DRAW",
        None,
        "OWNER_DRAW_WITHHOLDING",
    ),
    Account("owner_contribution", "事業主借", "OWNER_CONTRIBUTION", None, "OWNER_CONTRIBUTION"),
    Account("capital", "元入金", "CAPITAL", None, "CAPITAL"),
    Account("sales", "売上高", "SALES", SALE),
    Account("home_consumption", "家事消費", "HOME_CONSUMPTION", SALE),
    Account("other_income", "雑収入", "OTHER_INCOME", SALE),
    Account(
        "bad_debt_allowance_reversal",
        "貸倒引当金戻入",
        "BAD_DEBT_ALLOWANCE_REVERSAL",
        SALE_OUT,
    ),
    Account("opening_inventory", "期首商品棚卸高", "OPENING_INVENTORY", PURCHASE_OUT),
    Account("purchases", "仕入高", "PURCHASES", STANDARD),
    Account("closing_inventory", "期末商品棚卸高", "CLOSING_INVENTORY", PURCHASE_OUT),
    Account("taxes_and_dues", "租税公課", "TAXES_AND_DUES", PURCHASE_OUT),
    Account(
        "interim_tax_expense",
        "租税公課（消費税の中間納付）",
        "TAXES_AND_DUES",
        PURCHASE_OUT,
        "INTERIM_TAX_EXPENSE",
    ),
    Account("packing_and_freight", "荷造運賃", "PACKING_AND_FREIGHT", STANDARD),
    Account("utilities", "水道光熱費", "UTILITIES", STANDARD),
    Account("travel", "旅費交通費", "TRAVEL", STANDARD),
    Account("communication", "通信費", "COMMUNICATION", STANDARD),
    Account("advertising", "広告宣伝費", "ADVERTISING", STANDARD),
    Account("entertainment", "接待交際費", "ENTERTAINMENT", STANDARD),
    Account("meetings", "会議費", "EXPENSE_EXTRA", STANDARD),
    Account("insurance", "損害保険料", "INSURANCE", PURCHASE_EXEMPT),
    Account("repairs", "修繕費", "REPAIRS", STANDARD),
    Account("supplies", "消耗品費", "SUPPLIES", STANDARD),
    Account("depreciation", "減価償却費", "DEPRECIATION", PURCHASE_OUT, "DEPRECIATION"),
    Account("welfare", "福利厚生費", "WELFARE", STANDARD),
    Account("wages", "給料賃金", "WAGES", PURCHASE_OUT),
    Account("outsourcing", "外注工賃", "OUTSOURCING", STANDARD),
    Account("interest", "利子割引料", "INTEREST", PURCHASE_EXEMPT),
    # 住宅は非課税、事務所は課税なので、既定を決めずに選ばせる
    Account("rent", "地代家賃", "RENT"),
    Account("bad_debts", "貸倒金", "BAD_DEBTS", PURCHASE_OUT),
    Account("books", "新聞図書費", "EXPENSE_EXTRA", STANDARD),
    Account("fees", "支払手数料", "EXPENSE_EXTRA", STANDARD),
    Account("miscellaneous", "雑費", "MISCELLANEOUS", STANDARD),
    Account("asset_retirement_loss", "固定資産除却損", "EXPENSE_EXTRA", PURCHASE_OUT),
    Account(
        "allowance_individual",
        "貸倒繰入（個別評価）",
        "BAD_DEBT_ALLOWANCE_INDIVIDUAL",
        PURCHASE_OUT,
    ),
    Account(
        "allowance_collective",
        "貸倒繰入（一括評価）",
        "BAD_DEBT_ALLOWANCE_COLLECTIVE",
        PURCHASE_OUT,
    ),
    Account("family_employee_salaries", "専従者給与", "FAMILY_EMPLOYEE_SALARIES", PURCHASE_OUT),
)


class Hint(NamedTuple):
    """科目を選ぶ画面に出す説明。"""

    example: str
    is_common: bool = False
    tax_note: str | None = None


HINTS: Final = {
    "sales": Hint("仕事の報酬、商品の代金", is_common=True),
    "communication": Hint("電話、ネット回線、切手", is_common=True),
    "supplies": Hint("文具、少額の機器", is_common=True),
    "travel": Hint("電車、タクシー、出張の宿泊", is_common=True),
    "meetings": Hint("打合せの飲食、会場代", is_common=True),
    "entertainment": Hint("取引先との会食、贈り物", is_common=True),
    "fees": Hint("振込や決済の手数料", is_common=True),
    "books": Hint("書籍、有料の記事", is_common=True),
    "outsourcing": Hint("ほかの事業者に頼んだ仕事", is_common=True),
    "rent": Hint(
        "事務所や駐車場の賃料",
        is_common=True,
        tax_note="住宅として借りた家は「非課税仕入」、事務所や駐車場は「課税仕入」",
    ),
    "utilities": Hint("電気、ガス、水道", is_common=True),
    "taxes_and_dues": Hint("個人事業税、固定資産税、印紙", is_common=True),
    "owner_draw": Hint("生活費、所得税、住民税、国民健康保険", is_common=True),
    "owner_contribution": Hint("個人のお金での支払い、預金の利息", is_common=True),
    "advertising": Hint("広告、宣伝用のサイト"),
    "insurance": Hint("事務所や事業用の物の保険"),
    "repairs": Hint("機器や事務所の修理"),
    "packing_and_freight": Hint("商品の発送、梱包の材料"),
    "welfare": Hint("従業員の健康診断や慶弔"),
    "interest": Hint("事業の借入金の利息"),
    "miscellaneous": Hint("ほかに当てはまらない少額の経費"),
    "other_income": Hint("事業に伴う、売上でない収入"),
    "tools": Hint("高額な機器や家具。固定資産にも登録する"),
    "prepaid_expenses": Hint("翌年の分を先に払った経費"),
    "accrued_liabilities": Hint("まだ払っていない経費"),
    "deposits_received": Hint("源泉徴収した所得税など"),
}


class TaxCategory(NamedTuple):
    code: str
    name: str
    side: str
    treatment: str
    rate_kind: str | None = None


_RATES = (
    ("standard", "標準税率", "STANDARD"),
    ("reduced_food", "軽減税率（飲食料品）", "REDUCED_FOOD"),
    ("reduced_news", "軽減税率（新聞）", "REDUCED_NEWSPAPER"),
)
_TAXABLE_SIDES = (
    ("sale", "課税売上", "SALE"),
    ("sale_return", "課税売上の返品と値引き", "SALE_RETURN"),
    ("purchase", "課税仕入", "PURCHASE"),
    ("purchase_return", "課税仕入の返品と値引き", "PURCHASE_RETURN"),
    ("bad_debt", "課税売上の貸倒れ", "BAD_DEBT"),
    ("bad_debt_recovery", "貸倒れの回収", "BAD_DEBT_RECOVERY"),
)

TAX_CATEGORIES: Final = (
    *(
        TaxCategory(f"{s}_taxable_{r}", f"{sn} {rn}", side, "TAXABLE", kind)
        for s, sn, side in _TAXABLE_SIDES
        for r, rn, kind in _RATES
    ),
    TaxCategory("sale_export", "輸出免税売上", "SALE", "EXPORT"),
    TaxCategory("sale_exempt", "非課税売上", "SALE", "EXEMPT"),
    TaxCategory(SALE_OUT, "不課税の収入", "SALE", "OUT_OF_SCOPE"),
    TaxCategory(PURCHASE_EXEMPT, "非課税仕入", "PURCHASE", "EXEMPT"),
    TaxCategory(PURCHASE_OUT, "不課税の支払い", "PURCHASE", "OUT_OF_SCOPE"),
)
