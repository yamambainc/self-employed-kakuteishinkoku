"""計算の前の、入力の検査。誤りは、最初の 1 つで止めずにすべて集める。"""

from __future__ import annotations

from collections.abc import Iterator

from filing.domain.income_tax.ages import age_at_year_end
from filing.domain.income_tax.business import needs_revenue_two_years_ago
from filing.domain.income_tax.context import Context
from filing.domain.income_tax.errors import Finding
from filing.domain.income_tax.inputs import (
    Declared,
    IncomeKind,
    LossKind,
    Relation,
    ReturnInput,
    ReturnType,
)

MIN_EMPLOYEE_AGE = 15
MIN_WORKED_MONTHS = 6
NO_EXPENSE_KINDS = {IncomeKind.SALARY, IncomeKind.PUBLIC_PENSION, IncomeKind.INTEREST}


def find_input_errors(ctx: Context, data: ReturnInput) -> tuple[Finding, ...]:
    found = [
        *(Finding(c, "負の額は入力できない", i) for c, i, amount in _amounts(data) if amount < 0),
        *_other_incomes(data),
        *_carryovers(data),
        *_family(data),
    ]
    if data.closing.unpaid_withheld > data.closing.withheld:
        found.append(Finding("closing", "未納付の額が、源泉徴収税額より多い"))
    if data.taxpayer.declared >= {Declared.SINGLE_PARENT, Declared.WIDOW}:
        message = "寡婦控除とひとり親控除は、どちらか 1 つだけを受けられる"
        found.append(Finding("declared", message))
    if data.revenue_two_years_ago is None and needs_revenue_two_years_ago(ctx, data):
        found.append(Finding("revenue_two_years_ago", "前々年分の収入の入力が要る"))
    # 1 件の中の 2 つの額が負でも、同じ誤りは 1 つにする
    return tuple(dict.fromkeys(found))


def find_confirmations(data: ReturnInput) -> tuple[Finding, ...]:
    """計算は止めないが、利用者に確かめてもらうこと。"""
    if data.closing.return_type is ReturnType.WHITE:
        return ()
    message = "青色事業専従者の従事期間が 6 か月以下。開業した年などの例外に当たるかを確かめる"
    return tuple(
        Finding("family_employee_months", message, i)
        for i, m in enumerate(data.family)
        if m.family_employee and m.worked_months <= MIN_WORKED_MONTHS
    )


def _amounts(data: ReturnInput) -> Iterator[tuple[str, int | None, int]]:
    closing = data.closing
    for amount in (
        closing.revenue,
        closing.family_salary,
        closing.withheld,
        closing.unpaid_withheld,
    ):
        yield "closing", None, amount
    yield "tax_prepayment", None, data.prepaid
    for i, income in enumerate(data.other_incomes):
        for amount in (
            income.revenue,
            income.expense,
            income.withheld,
            income.unpaid_withheld,
            income.land_loan_interest,
        ):
            yield "other_income", i, amount
    for i, loss in enumerate(data.carryovers):
        yield "loss_carryover", i, loss.amount
    for i, member in enumerate(data.family):
        yield "family_member", i, member.income
        yield "family_member", i, member.salary
    for kind, amount in data.payments.premiums.items():
        yield f"deduction_item.{kind.value}", None, amount
    if medical := data.payments.medical:
        for amount in (medical.paid, medical.reimbursed):
            yield "deduction_item.MEDICAL", None, amount
    if casualty := data.payments.casualty:
        for amount in (casualty.loss, casualty.reimbursed, casualty.disaster_related):
            yield "deduction_item.CASUALTY", None, amount


def _other_incomes(data: ReturnInput) -> Iterator[Finding]:
    for i, income in enumerate(data.other_incomes):
        if income.kind in NO_EXPENSE_KINDS and income.expense:
            yield Finding("other_income", "経費を引けない種類の所得に、経費がある", i)
        if income.unpaid_withheld > income.withheld:
            yield Finding("other_income", "未納付の額が、源泉徴収税額より多い", i)


def _carryovers(data: ReturnInput) -> Iterator[Finding]:
    seen = set()
    for i, loss in enumerate(data.carryovers):
        if loss.origin_year >= data.year:
            yield Finding("loss_carryover", "損失の生じた年分が、申告する年分より前でない", i)
        if loss.kind is LossKind.NET_LOSS and loss.origin_return_type is ReturnType.WHITE:
            yield Finding("loss_carryover", "白色申告の年分の純損失は繰り越せない", i)
        if (key := (loss.origin_year, loss.kind)) in seen:
            yield Finding("loss_carryover", "同じ年分の同じ種類の損失が 2 つある", i)
        seen.add(key)


def _family(data: ReturnInput) -> Iterator[Finding]:
    if sum(m.relation is Relation.SPOUSE for m in data.family) > 1:
        yield Finding("spouse", "配偶者が 2 人以上いる")
    white = data.closing.return_type is ReturnType.WHITE
    for i, member in enumerate(data.family):
        if not member.family_employee:
            continue
        if age_at_year_end(member.birth_date, data.year) < MIN_EMPLOYEE_AGE:
            yield Finding("family_employee", "事業専従者の年齢が、15 歳以上の要件に合わない", i)
        if white and member.worked_months <= MIN_WORKED_MONTHS:
            message = "事業専従者の従事期間が、6 か月を超える要件に合わない"
            yield Finding("family_employee", message, i)
