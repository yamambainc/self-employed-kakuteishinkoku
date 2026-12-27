"""損益計算書の行の並びと、合計の作り方。

青色は青色申告決算書、白色は収支内訳書の順に並べる。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from books.domain.report_lines import REPORT_LINES

# 白色の書類に無い行を、入れる行
WHITE_DESTINATIONS: Final[Mapping[str, str]] = {
    "BAD_DEBT_ALLOWANCE_REVERSAL": "OTHER_INCOME",
    "BAD_DEBT_ALLOWANCE_INDIVIDUAL": "EXPENSE_EXTRA",
}
# 白色では使えず、行き先も無い行
WHITE_UNUSABLE: Final = ("BAD_DEBT_ALLOWANCE_COLLECTIVE", "FAMILY_EMPLOYEE_SALARIES")


@dataclass(frozen=True)
class Row:
    """key は report_line か、合計の名前。合計では、terms の行に符号を掛けて足す。"""

    key: str
    name: str
    terms: tuple[tuple[str, int], ...] = ()

    @property
    def is_total(self) -> bool:
        return bool(self.terms)


def _lines(*codes: str) -> list[Row]:
    return [Row(c, REPORT_LINES[c][1]) for c in codes]


def _plus(*codes: str) -> tuple[tuple[str, int], ...]:
    return tuple((c, 1) for c in codes)


_REVENUE = ("SALES", "HOME_CONSUMPTION", "OTHER_INCOME")
_COST = (
    *_lines("OPENING_INVENTORY", "PURCHASES"),
    Row("COST_SUBTOTAL", "小計", _plus("OPENING_INVENTORY", "PURCHASES")),
    *_lines("CLOSING_INVENTORY"),
    Row("COST_OF_SALES", "差引原価", (("COST_SUBTOTAL", 1), ("CLOSING_INVENTORY", -1))),
    Row("GROSS_PROFIT", "差引金額", (("REVENUE", 1), ("COST_OF_SALES", -1))),
)
_COMMON = (
    "TAXES_AND_DUES",
    "PACKING_AND_FREIGHT",
    "UTILITIES",
    "TRAVEL",
    "COMMUNICATION",
    "ADVERTISING",
    "ENTERTAINMENT",
    "INSURANCE",
    "REPAIRS",
    "SUPPLIES",
)
_BLUE_EXPENSES = (
    *_COMMON,
    "DEPRECIATION",
    "WELFARE",
    "WAGES",
    "OUTSOURCING",
    "INTEREST",
    "RENT",
    "BAD_DEBTS",
    "EXPENSE_EXTRA",
    "MISCELLANEOUS",
)
_WHITE_EXPENSES = (
    "WAGES",
    "OUTSOURCING",
    "DEPRECIATION",
    "BAD_DEBTS",
    "RENT",
    "INTEREST",
    *_COMMON,
    "WELFARE",
    "EXPENSE_EXTRA",
    "MISCELLANEOUS",
    *WHITE_UNUSABLE,
)
_ALLOWANCES = (
    "FAMILY_EMPLOYEE_SALARIES",
    "BAD_DEBT_ALLOWANCE_INDIVIDUAL",
    "BAD_DEBT_ALLOWANCE_COLLECTIVE",
)

LAYOUTS: Final[Mapping[str, tuple[Row, ...]]] = {
    "BLUE": (
        *_lines(*_REVENUE),
        Row("REVENUE", "売上（収入）金額", _plus(*_REVENUE)),
        *_COST,
        *_lines(*_BLUE_EXPENSES),
        Row("EXPENSES", "経費の計", _plus(*_BLUE_EXPENSES)),
        Row("PROFIT", "差引金額", (("GROSS_PROFIT", 1), ("EXPENSES", -1))),
        *_lines("BAD_DEBT_ALLOWANCE_REVERSAL", *_ALLOWANCES),
        Row(
            "INCOME",
            "青色申告特別控除前の所得金額",
            (("PROFIT", 1), ("BAD_DEBT_ALLOWANCE_REVERSAL", 1), *((c, -1) for c in _ALLOWANCES)),
        ),
    ),
    "WHITE": (
        *_lines(*_REVENUE),
        Row("REVENUE", "収入金額の計", _plus(*_REVENUE)),
        *_COST,
        *_lines(*_WHITE_EXPENSES),
        Row("EXPENSES", "経費計", _plus(*_WHITE_EXPENSES)),
        Row("INCOME", "専従者控除前の所得金額", (("GROSS_PROFIT", 1), ("EXPENSES", -1))),
    ),
}


def destination(report_line: str, return_type: str) -> str:
    """申告の種類の書類で、金額を入れる行。"""
    if return_type == "WHITE":
        return WHITE_DESTINATIONS.get(report_line, report_line)
    return report_line


def fill(
    layout: Sequence[Row], amounts: Mapping[str, Sequence[int]], width: int
) -> dict[str, list[int]]:
    """行ごとの金額の列。amounts は、増える向きを正とした report_line ごとの列。"""
    filled: dict[str, list[int]] = {}
    for row in layout:
        if row.is_total:
            filled[row.key] = [
                sum(filled[key][i] * sign for key, sign in row.terms) for i in range(width)
            ]
        else:
            filled[row.key] = list(amounts.get(row.key, [0] * width))
    return filled
