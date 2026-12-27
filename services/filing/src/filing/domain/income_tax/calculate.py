"""段階を順につなぐ。"""

from __future__ import annotations

from collections.abc import Iterator

from filing.domain.income_tax.checks import find_problems
from filing.domain.income_tax.context import Context, Rules
from filing.domain.income_tax.deductions import calculate_deductions
from filing.domain.income_tax.errors import InputError
from filing.domain.income_tax.inputs import IncomeKind, LossKind, ReturnInput
from filing.domain.income_tax.losses import FORM_LOSSES, apply_carryovers, new_losses
from filing.domain.income_tax.other_income import calculate_incomes
from filing.domain.income_tax.result import IncomeTaxResult
from filing.domain.income_tax.tax import calculate_tax, settle

SEPARATE_KINDS = {
    IncomeKind.GENERAL_STOCK,
    IncomeKind.LISTED_STOCK,
    IncomeKind.LISTED_DIVIDEND,
    IncomeKind.FUTURES,
}
NO_EXPENSE_KINDS = {IncomeKind.SALARY, IncomeKind.PUBLIC_PENSION, IncomeKind.INTEREST}


def calculate(data: ReturnInput, rules: Rules) -> IncomeTaxResult:
    _check_input(data)
    ctx = Context(data.year, rules)
    stage = calculate_incomes(ctx, data)
    after = apply_carryovers(ctx, data, stage)
    deductions = calculate_deductions(ctx, data, stage.netting.total_income, after.total)
    tax = calculate_tax(ctx, after, deductions.total, stage.dividend_credit_base)
    settlement = settle(ctx, data, tax)
    # 雑損控除は、ほかの控除より先に引く。引ききれない額が雑損失になる
    losses = new_losses(ctx, data, stage, max(0, deductions.casualty - after.total))
    uses_loss_form = (
        stage.netting.net_loss > 0
        or any(loss.kind is LossKind.CASUALTY_LOSS for loss in losses)
        or any(use.remaining and use.source.kind in FORM_LOSSES for use in after.uses)
    )
    return IncomeTaxResult(
        year=data.year,
        incomes=stage.incomes,
        netting=stage.netting,
        after_carryover=after,
        deductions=deductions,
        tax=tax,
        settlement=settlement,
        new_losses=losses,
        uses_loss_form=uses_loss_form,
        uses_separate_form=not uses_loss_form
        and (
            any(i.kind in SEPARATE_KINDS for i in data.other_incomes)
            or any(use.remaining and use.source.kind not in FORM_LOSSES for use in after.uses)
        ),
        problems=find_problems(data, stage, after, deductions, tax, losses),
        steps=ctx.steps,
    )


def _amounts(data: ReturnInput) -> Iterator[tuple[str, int]]:
    closing = data.closing
    yield "closing", closing.revenue
    yield "closing", closing.family_salary
    yield "closing", closing.withheld
    yield "closing", closing.unpaid_withheld
    yield "tax_prepayment", data.prepaid
    for income in data.other_incomes:
        for amount in (
            income.revenue,
            income.expense,
            income.withheld,
            income.unpaid_withheld,
            income.land_loan_interest,
        ):
            yield "other_income", amount
    for loss in data.carryovers:
        yield "loss_carryover", loss.amount
    for member in data.family:
        yield "family_member", member.income
        yield "family_member", member.salary
    for amount in data.payments.premiums.values():
        yield "deduction_item", amount
    if medical := data.payments.medical:
        yield "deduction_item", medical.paid
        yield "deduction_item", medical.reimbursed
    if casualty := data.payments.casualty:
        yield "deduction_item", casualty.loss
        yield "deduction_item", casualty.reimbursed
        yield "deduction_item", casualty.disaster_related


def _check_input(data: ReturnInput) -> None:
    for code, amount in _amounts(data):
        if amount < 0:
            raise InputError(code, "負の額は入力できない")
    for income in data.other_incomes:
        if income.kind in NO_EXPENSE_KINDS and income.expense:
            raise InputError("other_income", "経費を引けない種類の所得に、経費がある")
        if income.unpaid_withheld > income.withheld:
            raise InputError("other_income", "未納付の額が、源泉徴収税額より多い")
    if data.closing.unpaid_withheld > data.closing.withheld:
        raise InputError("closing", "未納付の額が、源泉徴収税額より多い")
