"""段階を順につなぐ。"""

from __future__ import annotations

from filing.domain.income_tax.checks import find_problems
from filing.domain.income_tax.context import Context, Rules
from filing.domain.income_tax.deductions import calculate_deductions
from filing.domain.income_tax.errors import InputError
from filing.domain.income_tax.input_checks import find_confirmations, find_input_errors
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


def calculate(data: ReturnInput, rules: Rules) -> IncomeTaxResult:
    ctx = Context(data.year, rules)
    if errors := find_input_errors(ctx, data):
        raise InputError(errors)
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
        offsets=stage.offsets,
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
        confirmations=find_confirmations(data),
        steps=ctx.steps,
    )
