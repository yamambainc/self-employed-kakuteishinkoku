"""検算。計算と違う道筋で同じ額になることを確かめる。合わなければ書類を出力しない。"""

from __future__ import annotations

from collections.abc import Iterator

from filing.domain.income_tax.inputs import LossCarryover, ReturnInput, ReturnType
from filing.domain.income_tax.other_income import IncomeStage
from filing.domain.income_tax.result import AfterCarryover, Deductions, Tax


def find_problems(
    data: ReturnInput,
    stage: IncomeStage,
    after: AfterCarryover,
    deductions: Deductions,
    tax: Tax,
    losses: tuple[LossCarryover, ...],
) -> tuple[str, ...]:
    return tuple(
        message
        for ok, message in _conditions(data, stage, after, deductions, tax, losses)
        if not ok
    )


def _conditions(
    data: ReturnInput,
    stage: IncomeStage,
    after: AfterCarryover,
    deductions: Deductions,
    tax: Tax,
    losses: tuple[LossCarryover, ...],
) -> Iterator[tuple[bool, str]]:
    closing, incomes, netting = data.closing, stage.incomes, stage.netting
    from_business = incomes.blue_special_deduction - incomes.blue_special_deduction_real_estate
    statement = closing.income_before_deductions - from_business - incomes.white_family_deduction
    yield incomes.business == statement, "決算書の所得と、申告書の事業所得が一致しない"
    if closing.return_type is ReturnType.WHITE:
        yield closing.family_salary == 0, "白色申告の決算に、専従者給与がある"
        yield incomes.blue_special_deduction == 0, "白色申告に、青色申告特別控除がある"

    else:
        salaries = sum(m.salary for m in data.family if m.family_employee)
        yield (
            salaries == closing.family_salary,
            "専従者の給与の合計が、決算の専従者給与と合わない",
        )

    ordinary = (
        incomes.business
        + incomes.real_estate
        + incomes.interest
        + incomes.dividend
        + incomes.salary
        + incomes.misc
    )
    gains = incomes.transfer_short + incomes.transfer_long + incomes.occasional
    rest = netting.transfer_short + netting.transfer_long + netting.occasional
    if ordinary < 0:
        yield ordinary + gains == netting.ordinary + rest, "損益通算の前後で、所得の合計が合わない"
    yield netting.total == 0 or netting.net_loss == 0, "所得の合計と純損失の両方がある"

    before = netting.total_income
    used = sum(use.used for use in after.uses)
    yield before - used == after.total, "繰越損失を引いた額と、残った所得が合わない"
    yield (
        all(u.used + u.remaining <= u.source.amount for u in after.uses),
        "差し引いた額と繰り越す額の合計が、もとの損失より多い",
    )
    yield (
        sum(loss.amount for loss in losses)
        <= netting.net_loss + deductions.casualty + stage.listed_loss + stage.futures_loss,
        "翌年に繰り越す損失が、生じた損失より多い",
    )
    taxable = tax.taxable + tax.taxable_separate.sum()
    yield (
        taxable <= max(0, after.total - deductions.total),
        "課税所得が、所得から所得控除を引いた額より多い",
    )
    yield (
        tax.calculated == tax.comprehensive_tax + tax.separate_tax.sum(),
        "分離課税を含む税額の合計が合わない",
    )
