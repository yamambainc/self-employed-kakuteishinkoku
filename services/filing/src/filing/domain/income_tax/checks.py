"""検算。計算と違う道筋で同じ額になることを確かめる。合わなければ書類を出力しない。"""

from __future__ import annotations

from collections.abc import Iterator

from filing.domain.income_tax.errors import Finding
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
) -> tuple[Finding, ...]:
    return tuple(
        finding
        for ok, finding in _conditions(data, stage, after, deductions, tax, losses)
        if not ok
    )


def _conditions(
    data: ReturnInput,
    stage: IncomeStage,
    after: AfterCarryover,
    deductions: Deductions,
    tax: Tax,
    losses: tuple[LossCarryover, ...],
) -> Iterator[tuple[bool, Finding]]:
    closing, incomes, netting = data.closing, stage.incomes, stage.netting
    from_business = incomes.blue_special_deduction - incomes.blue_special_deduction_real_estate
    statement = closing.income_before_deductions - from_business - incomes.white_family_deduction
    yield (
        incomes.business == statement,
        Finding("business_income", "決算書の所得と、申告書の事業所得が一致しない"),
    )
    yield (
        incomes.business_revenue == closing.revenue,
        Finding("business_revenue", "決算の売上と、申告書の事業の収入金額が一致しない"),
    )
    if closing.return_type is ReturnType.WHITE:
        yield (
            closing.family_salary == 0,
            Finding("white_family_salary", "白色申告の決算に、専従者給与がある"),
        )
        yield (
            incomes.blue_special_deduction == 0,
            Finding("white_blue_deduction", "白色申告に、青色申告特別控除がある"),
        )

    else:
        salaries = sum(m.salary for m in data.family if m.family_employee)
        yield (
            salaries == closing.family_salary,
            Finding("family_salary", "専従者の給与の合計が、決算の専従者給与と合わない"),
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
        yield (
            ordinary + gains == netting.ordinary + rest,
            Finding("netting", "損益通算の前後で、所得の合計が合わない"),
        )
    yield (
        netting.total == 0 or netting.net_loss == 0,
        Finding("net_loss", "所得の合計と純損失の両方がある"),
    )

    before = netting.total_income
    used = sum(use.used for use in after.uses)
    yield (
        before - used == after.total,
        Finding("carryover_income", "繰越損失を引いた額と、残った所得が合わない"),
    )
    yield (
        all(
            u.used <= u.source.amount and u.remaining in (0, u.source.amount - u.used)
            for u in after.uses
        ),
        Finding("carryover_remaining", "差し引いた額と繰り越す額の合計が、もとの損失と合わない"),
    )
    yield (
        sum(loss.amount for loss in losses)
        == (netting.net_loss if closing.return_type is ReturnType.BLUE else 0)
        + max(0, deductions.casualty - after.total)
        + stage.listed_loss
        + stage.futures_loss,
        Finding("new_losses", "翌年に繰り越す損失が、生じた損失と合わない"),
    )
    taxable = tax.taxable + tax.taxable_separate.sum()
    yield (
        taxable <= max(0, after.total - deductions.total),
        Finding("taxable_income", "課税所得が、所得から所得控除を引いた額より多い"),
    )
    yield (
        tax.calculated == tax.comprehensive_tax + tax.separate_tax.sum(),
        Finding("calculated_tax", "分離課税を含む税額の合計が合わない"),
    )
