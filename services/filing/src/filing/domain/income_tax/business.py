"""事業所得と、青色申告特別控除、事業専従者控除。"""

from __future__ import annotations

from dataclasses import dataclass

from taxrules import codes

from filing.domain.income_tax.ages import age_at_year_end
from filing.domain.income_tax.context import Context
from filing.domain.income_tax.errors import InputError
from filing.domain.income_tax.inputs import FamilyMember, Relation, ReturnInput, ReturnType

MIN_EMPLOYEE_AGE = 15
MIN_WORKED_MONTHS = 6


@dataclass(frozen=True)
class BusinessIncome:
    business: int
    real_estate: int
    blue_deduction: int
    blue_deduction_real_estate: int
    blue_deduction_limit: int
    white_family_deduction: int


def calculate_business(ctx: Context, data: ReturnInput, real_estate_before: int) -> BusinessIncome:
    before = data.closing.income_before_deductions
    if data.closing.return_type is ReturnType.WHITE:
        deduction = _white_family_deduction(ctx, data, before)
        income = ctx.step(
            "事業所得 = 控除前の所得 − 事業専従者控除",
            {"控除前の所得": before, "事業専従者控除": deduction},
            before - deduction,
        )
        return BusinessIncome(income, real_estate_before, 0, 0, 0, deduction)

    limit = _blue_limit(ctx, data)
    # 限度額は、損益通算の前の黒字だけを合計して求める。不動産所得から先に引く
    profits = max(0, before) + max(0, real_estate_before)
    deduction = ctx.step(
        "青色申告特別控除 = 上限額と、黒字の合計の少ない方",
        {"上限額": limit, "黒字の合計": profits},
        min(limit, profits),
    )
    from_real_estate = min(deduction, max(0, real_estate_before))
    income = ctx.step(
        "事業所得 = 控除前の所得 − 青色申告特別控除（不動産所得から引いた残り）",
        {"控除前の所得": before, "引く額": deduction - from_real_estate},
        before - (deduction - from_real_estate),
    )
    return BusinessIncome(
        income, real_estate_before - from_real_estate, deduction, from_real_estate, limit, 0
    )


def blue_deduction_keys(data: ReturnInput, *, simple_revenue_limit: int | None) -> tuple[str, str]:
    """税マスタを引く区分。simple_revenue_limit は、簡易な記帳の収入の境界額。"""
    if data.closing.double_entry and data.closing.balanced:
        return "E_FILED", data.electronic_books.value
    if simple_revenue_limit is not None:
        if data.revenue_two_years_ago is None:
            raise InputError("revenue_two_years_ago", "前々年分の収入の入力が要る")
        if data.revenue_two_years_ago > simple_revenue_limit:
            return "SIMPLE_OVER_LIMIT", "NONE"
    return "SIMPLE", "NONE"


def _blue_limit(ctx: Context, data: ReturnInput) -> int:
    simple = ctx.rule_optional(codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT)
    keys = blue_deduction_keys(data, simple_revenue_limit=simple.amount() if simple else None)
    rule = ctx.rule(codes.BLUE_SPECIAL_DEDUCTION)
    row = rule.row(*keys)
    premise = "（期限内に e-Tax で申告する前提）" if keys[0] == "E_FILED" else ""
    return ctx.step(
        f"青色申告特別控除の上限額{premise}",
        {"記帳": keys[0], "電子帳簿": keys[1]},
        row.require_amount(),
        rule.reference(row),
    )


def _is_eligible(member: FamilyMember, year: int) -> bool:
    return (
        member.worked_months > MIN_WORKED_MONTHS
        and age_at_year_end(member.birth_date, year) >= MIN_EMPLOYEE_AGE
    )


def _white_family_deduction(ctx: Context, data: ReturnInput, before: int) -> int:
    employees = [m for m in data.family if m.family_employee]
    if not all(_is_eligible(m, data.year) for m in employees):
        raise InputError("family_employee", "事業専従者の年齢か従事月数が、要件に合わない")
    if not employees or before <= 0:
        return 0
    rule = ctx.rule(codes.FAMILY_EMPLOYEE_DEDUCTION)
    share = rule.round(before, len(employees) + 1)
    total = 0
    for member in employees:
        row = rule.row("SPOUSE" if member.relation is Relation.SPOUSE else "OTHER")
        total += ctx.step(
            "事業専従者控除 = 定額と、控除前の所得 ÷ (専従者の数 + 1) の少ない方",
            {"控除前の所得": before, "専従者の数": len(employees)},
            min(row.require_amount(), share),
            rule.reference(row),
        )
    return total
