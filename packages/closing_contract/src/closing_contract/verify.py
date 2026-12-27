"""作る側の検査。金額の食い違いがある内容を、外に出さない。"""

from collections.abc import Iterator

from closing_contract.model import ClosingContent
from closing_contract.report_lines import REPORT_LINES

# 事業主貸は、資産と同じ借方に出る
_DEBIT_EQUITY = "OWNER_DRAW"


def find_problems(content: ClosingContent) -> list[str]:
    """FINAL と TRIAL のどちらでも、合わなければならない条件。"""
    return [message for is_valid, message in _conditions(content) if not is_valid]


def find_final_problems(content: ClosingContent) -> list[str]:
    """FINAL だけで求める条件。"""
    return [message for is_valid, message in _final_conditions(content) if not is_valid]


def _conditions(content: ClosingContent) -> Iterator[tuple[bool, str]]:
    sheet, statement = content.balance_sheet, content.income_statement
    for name in ("opening_amount", "closing_amount"):
        debit = credit = 0
        for row in sheet.rows:
            amount = getattr(row, name)
            is_debit = (
                REPORT_LINES[row.report_line].category == "ASSET"
                or row.report_line == _DEBIT_EQUITY
            )
            debit += amount if is_debit else 0
            credit += 0 if is_debit else amount
        if name == "closing_amount":
            credit += sheet.income_amount
        label = "期首" if name == "opening_amount" else "期末"
        yield debit == credit, f"貸借対照表の{label}の貸借が一致しない"
    yield (
        statement.income_before_deductions_amount == sheet.income_amount,
        "損益計算書の所得と、貸借対照表のその年の損益が一致しない",
    )
    yield (
        _income(content) == statement.income_before_deductions_amount,
        "損益計算書の行の合計と、所得が一致しない",
    )
    amounts = {row.report_line: row.amount for row in statement.rows}
    breakdowns = content.breakdowns
    for line, monthly, partners in (
        (
            "SALES",
            sum(m.sales_amount for m in statement.monthly),
            sum(p.amount for p in breakdowns.sales_by_partner),
        ),
        (
            "PURCHASES",
            sum(m.purchases_amount for m in statement.monthly),
            sum(p.amount for p in breakdowns.purchases_by_partner),
        ),
    ):
        name = REPORT_LINES[line].name
        yield monthly == amounts.get(line, 0), f"月別の合計と、{name}が一致しない"
        yield partners == amounts.get(line, 0), f"取引先別の合計と、{name}が一致しない"
    for item in statement.rows:
        if REPORT_LINES[item.report_line].is_extra:
            yield (
                sum(a.amount for a in item.accounts) == item.amount,
                "追加した科目の合計と、行の金額が一致しない",
            )
    yield len(statement.monthly) == 12, "月別の金額が 12 か月分ない"


def _income(content: ClosingContent) -> int:
    total = 0
    for row in content.income_statement.rows:
        is_added = (
            REPORT_LINES[row.report_line].category == "REVENUE"
            or row.report_line == "CLOSING_INVENTORY"
        )
        total += row.amount if is_added else -row.amount
    return total


def _final_conditions(content: ClosingContent) -> Iterator[tuple[bool, str]]:
    amounts = {row.report_line: row.amount for row in content.income_statement.rows}
    breakdowns = content.breakdowns
    yield (
        sum(d.expense_amount for d in breakdowns.depreciation) == amounts.get("DEPRECIATION", 0),
        "償却費の内訳の合計と、減価償却費が一致しない",
    )
    yield (
        sum(w.salary_amount + w.bonus_amount for w in breakdowns.wages) == amounts.get("WAGES", 0),
        "給料賃金の内訳の合計と、給料賃金が一致しない",
    )
    yield (
        sum(r.expense_amount for r in breakdowns.rents) == amounts.get("RENT", 0),
        "地代家賃の内訳の合計と、地代家賃が一致しない",
    )
    yield (
        sum(i.expense_amount for i in breakdowns.interests) <= amounts.get("INTEREST", 0),
        "利子割引料の内訳の合計が、利子割引料より多い",
    )
