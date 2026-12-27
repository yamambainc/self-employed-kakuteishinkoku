"""決算書の行の名前。勘定科目は、必ずどれか 1 つに入る。

青色申告決算書と収支内訳書の科目を合わせた一覧とし、青色の並び順に置く。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

Category = Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"]
ReturnType = Literal["BLUE", "WHITE"]


@dataclass(frozen=True)
class ReportLine:
    category: Category
    name: str
    # 白色の書類に無い行の、行き先。無ければ、白色では使えない
    white_destination: str | None = None
    is_blue_only: bool = False
    # 利用者が追加した科目を入れる行
    is_extra: bool = False


def _asset(name: str) -> ReportLine:
    return ReportLine("ASSET", name)


def _liability(name: str) -> ReportLine:
    return ReportLine("LIABILITY", name)


def _expense(name: str) -> ReportLine:
    return ReportLine("EXPENSE", name)


REPORT_LINES: Final[Mapping[str, ReportLine]] = {
    "CASH": _asset("現金"),
    "CHECKING_DEPOSIT": _asset("当座預金"),
    "TIME_DEPOSIT": _asset("定期預金"),
    "OTHER_DEPOSIT": _asset("その他の預金"),
    "NOTES_RECEIVABLE": _asset("受取手形"),
    "ACCOUNTS_RECEIVABLE": _asset("売掛金"),
    "SECURITIES": _asset("有価証券"),
    "INVENTORY": _asset("棚卸資産"),
    "PREPAYMENTS": _asset("前払金"),
    "LOANS_RECEIVABLE": _asset("貸付金"),
    "BUILDINGS": _asset("建物"),
    "BUILDING_EQUIPMENT": _asset("建物附属設備"),
    "MACHINERY": _asset("機械装置"),
    "VEHICLES": _asset("車両運搬具"),
    "TOOLS": _asset("工具器具備品"),
    "LAND": _asset("土地"),
    "ASSET_EXTRA": ReportLine("ASSET", "資産の追加", is_extra=True),
    "NOTES_PAYABLE": _liability("支払手形"),
    "ACCOUNTS_PAYABLE": _liability("買掛金"),
    "BORROWINGS": _liability("借入金"),
    "ACCRUED_LIABILITIES": _liability("未払金"),
    "ADVANCES_RECEIVED": _liability("前受金"),
    "DEPOSITS_RECEIVED": _liability("預り金"),
    "BAD_DEBT_ALLOWANCE": _liability("貸倒引当金"),
    "LIABILITY_EXTRA": ReportLine("LIABILITY", "負債の追加", is_extra=True),
    "OWNER_DRAW": ReportLine("EQUITY", "事業主貸"),
    "OWNER_CONTRIBUTION": ReportLine("EQUITY", "事業主借"),
    "CAPITAL": ReportLine("EQUITY", "元入金"),
    "SALES": ReportLine("REVENUE", "売上金額"),
    "HOME_CONSUMPTION": ReportLine("REVENUE", "家事消費"),
    "OTHER_INCOME": ReportLine("REVENUE", "そのほかの収入"),
    "BAD_DEBT_ALLOWANCE_REVERSAL": ReportLine(
        "REVENUE", "貸倒引当金の戻し入れ", white_destination="OTHER_INCOME", is_blue_only=True
    ),
    "OPENING_INVENTORY": _expense("期首商品棚卸高"),
    "PURCHASES": _expense("仕入金額"),
    "CLOSING_INVENTORY": _expense("期末商品棚卸高"),
    "TAXES_AND_DUES": _expense("租税公課"),
    "PACKING_AND_FREIGHT": _expense("荷造運賃"),
    "UTILITIES": _expense("水道光熱費"),
    "TRAVEL": _expense("旅費交通費"),
    "COMMUNICATION": _expense("通信費"),
    "ADVERTISING": _expense("広告宣伝費"),
    "ENTERTAINMENT": _expense("接待交際費"),
    "INSURANCE": _expense("損害保険料"),
    "REPAIRS": _expense("修繕費"),
    "SUPPLIES": _expense("消耗品費"),
    "DEPRECIATION": _expense("減価償却費"),
    "WELFARE": _expense("福利厚生費"),
    "WAGES": _expense("給料賃金"),
    "OUTSOURCING": _expense("外注工賃"),
    "INTEREST": _expense("利子割引料"),
    "RENT": _expense("地代家賃"),
    "BAD_DEBTS": _expense("貸倒金"),
    "EXPENSE_EXTRA": ReportLine("EXPENSE", "経費の追加", is_extra=True),
    "MISCELLANEOUS": _expense("雑費"),
    "BAD_DEBT_ALLOWANCE_INDIVIDUAL": ReportLine(
        "EXPENSE",
        "個別評価の貸倒引当金の繰り入れ",
        white_destination="EXPENSE_EXTRA",
        is_blue_only=True,
    ),
    "BAD_DEBT_ALLOWANCE_COLLECTIVE": ReportLine(
        "EXPENSE", "一括評価の貸倒引当金の繰り入れ", is_blue_only=True
    ),
    "FAMILY_EMPLOYEE_SALARIES": ReportLine("EXPENSE", "専従者給与", is_blue_only=True),
}

# 追加用の行に入る科目の数。書類に欄が無い組み合わせは、数えない
EXTRA_LIMITS: Final[Mapping[tuple[ReturnType, str], int]] = {
    ("BLUE", "EXPENSE_EXTRA"): 6,
    ("BLUE", "ASSET_EXTRA"): 5,
    ("BLUE", "LIABILITY_EXTRA"): 12,
    ("WHITE", "EXPENSE_EXTRA"): 5,
}


# 追加用の行に書く、科目の名前の文字数。e-Tax のデータの上限に合わせる
EXTRA_NAME_LENGTH: Final = 10


def destination(code: str, return_type: ReturnType) -> str | None:
    """申告の種類の書類で、金額を入れる行。使えず行き先も無ければ None。"""
    line = REPORT_LINES[code]
    if return_type == "WHITE" and line.is_blue_only:
        return line.white_destination
    return code
