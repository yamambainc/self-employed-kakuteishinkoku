"""年分で使う書類の選び方と、要るが作らない書類。"""

from collections.abc import Iterator
from typing import Final

from filing.types.calculation import Calculated
from filing.types.reports import NotMade, Report

CONSUMPTION_TAX: Final[Report] = "consumption-tax-return"
NAMES: Final[dict[Report, str]] = {
    "blue-return": "青色申告決算書",
    "income-expense-statement": "収支内訳書",
    "income-tax-return": "確定申告書",
    "consumption-tax-return": "消費税の申告書と付表",
}


def income_tax_reports(return_type: str) -> tuple[Report, ...]:
    """年分で使う、所得税の書類。"""
    first: Report = "blue-return" if return_type == "BLUE" else "income-expense-statement"
    return (first, "income-tax-return")


def not_made(found: Calculated) -> Iterator[NotMade]:
    """この年分で要るが、このツールでは作らない書類。"""
    kinds = {x.kind for x in found.inputs.other_incomes}
    deductions = {x.kind: x for x in found.inputs.deductions}
    carried = {x.value.kind.value for x in found.losses} | {
        x.kind.value for x in found.result.new_losses
    }
    statement = NAMES[income_tax_reports(found.closing.return_type)[0]]
    stocks = kinds & {"GENERAL_STOCK", "LISTED_STOCK"}
    if "REAL_ESTATE" in kinds:
        yield NotMade(name=f"{statement}（不動産所得用）", reason="不動産所得がある")
    if "TRANSFER" in kinds:
        yield NotMade(name="譲渡所得の内訳書（総合課税用）", reason="総合課税の譲渡所得がある")
    if stocks:
        yield NotMade(
            name="株式等に係る譲渡所得等の金額の計算明細書", reason="株式等の譲渡所得がある"
        )
    if "LISTED_STOCK" in carried or {"LISTED_STOCK", "LISTED_DIVIDEND"} <= kinds:
        yield NotMade(
            name="確定申告書付表（上場株式等に係る譲渡損失の損益通算及び繰越控除用）",
            reason="上場株式等の譲渡損失を、配当と通算するか、繰り越すとき",
        )
    if "FUTURES" in kinds:
        yield NotMade(
            name="先物取引に係る雑所得等の金額の計算明細書", reason="先物取引の所得がある"
        )
    if "FUTURES" in carried:
        yield NotMade(
            name="確定申告書付表（先物取引に係る繰越損失用）", reason="先物取引の損失を繰り越す"
        )
    if medical := deductions.get("MEDICAL"):
        yield NotMade(
            name="セルフメディケーション税制の明細書"
            if medical.is_self_medication
            else "医療費控除の明細書",
            reason="医療費控除を受ける",
        )
    allowance = found.content.breakdowns.bad_debt_allowance
    if allowance and allowance.individual_amount:
        yield NotMade(
            name="個別評価による貸倒引当金に関する明細書",
            reason="個別評価の貸倒引当金を繰り入れている",
        )
