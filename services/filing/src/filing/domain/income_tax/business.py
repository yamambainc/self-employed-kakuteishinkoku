"""事業所得と、青色申告特別控除、事業専従者控除。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from taxrules import codes

from filing.domain.income_tax.context import Context, Rules
from filing.domain.income_tax.inputs import ElectronicBooks, Relation, ReturnInput, ReturnType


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
            target="incomes.business",
        )
        return BusinessIncome(income, real_estate_before, 0, 0, 0, deduction)

    limit = _blue_limit(ctx, data)
    # 限度額は、損益通算の前の黒字だけを合計して求める。不動産所得から先に引く
    profits = max(0, before) + max(0, real_estate_before)
    deduction = ctx.step(
        "青色申告特別控除 = 上限額と、黒字の合計の少ない方",
        {"上限額": limit, "黒字の合計": profits},
        min(limit, profits),
        target="incomes.blue_special_deduction",
    )
    from_real_estate = min(deduction, max(0, real_estate_before))
    income = ctx.step(
        "事業所得 = 控除前の所得 − 青色申告特別控除（不動産所得から引いた残り）",
        {"控除前の所得": before, "引く額": deduction - from_real_estate},
        before - (deduction - from_real_estate),
        target="incomes.business",
    )
    return BusinessIncome(
        income, real_estate_before - from_real_estate, deduction, from_real_estate, limit, 0
    )


def needs_revenue_two_years_ago(ctx: Context, data: ReturnInput) -> bool:
    """簡易な記帳の上限額が、前々年分の収入で変わる年分か。"""
    closing = data.closing
    return (
        closing.return_type is ReturnType.BLUE
        and not (closing.double_entry and closing.balanced)
        and ctx.rule_optional(codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT) is not None
    )


def _blue_keys(ctx: Context, data: ReturnInput) -> tuple[str, str]:
    """税マスタを引く区分。"""
    if data.closing.double_entry and data.closing.balanced:
        return "E_FILED", data.electronic_books.value
    limit = ctx.rule_optional(codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT)
    if limit and (data.revenue_two_years_ago or 0) > limit.amount():
        return "SIMPLE_OVER_LIMIT", "NONE"
    return "SIMPLE", "NONE"


class BlueCondition(StrEnum):
    """青色申告特別控除の上限額を上げる条件。"""

    DOUBLE_ENTRY = "DOUBLE_ENTRY"
    BALANCED = "BALANCED"
    ELECTRONIC_BOOKS = "ELECTRONIC_BOOKS"


@dataclass(frozen=True)
class BlueOption:
    """足りない条件と、それをすべて満たしたときの上限額。"""

    missing: tuple[BlueCondition, ...]
    limit: int


def blue_deduction_options(data: ReturnInput, rules: Rules) -> tuple[BlueOption, ...]:
    """上限額が今より上がるものだけを、足りない条件の少ない順に返す。"""
    if data.closing.return_type is ReturnType.WHITE:
        return ()
    ctx = Context(data.year, rules)
    rule = ctx.rule(codes.BLUE_SPECIAL_DEDUCTION)
    best = rule.amount(*_blue_keys(ctx, data))
    missing: list[BlueCondition] = []
    if not data.closing.double_entry:
        missing.append(BlueCondition.DOUBLE_ENTRY)
    if not data.closing.balanced:
        missing.append(BlueCondition.BALANCED)
    data = replace(data, closing=replace(data.closing, double_entry=True, balanced=True))
    found = []
    for books in (data.electronic_books, ElectronicBooks.SUPERIOR):
        if books is not data.electronic_books:
            missing.append(BlueCondition.ELECTRONIC_BOOKS)
        limit = rule.amount(*_blue_keys(ctx, replace(data, electronic_books=books)))
        if limit > best:
            found.append(BlueOption(tuple(missing), limit))
            best = limit
    return tuple(found)


def _blue_limit(ctx: Context, data: ReturnInput) -> int:
    keys = _blue_keys(ctx, data)
    rule = ctx.rule(codes.BLUE_SPECIAL_DEDUCTION)
    row = rule.row(*keys)
    premise = "（期限内に e-Tax で申告する前提）" if keys[0] == "E_FILED" else ""
    return ctx.step(
        f"青色申告特別控除の上限額{premise}",
        {"記帳": keys[0], "電子帳簿": keys[1]},
        row.require_amount(),
        rule.reference(row),
        target="incomes.blue_special_deduction_limit",
    )


def _white_family_deduction(ctx: Context, data: ReturnInput, before: int) -> int:
    employees = [m for m in data.family if m.family_employee]
    if not employees or before <= 0:
        return 0
    rule = ctx.rule(codes.FAMILY_EMPLOYEE_DEDUCTION)
    share = rule.round(before, len(employees) + 1)
    target = "incomes.white_family_deduction"
    parts = []
    for member in employees:
        row = rule.row("SPOUSE" if member.relation is Relation.SPOUSE else "OTHER")
        part = ctx.step(
            "事業専従者控除 = 定額と、控除前の所得 ÷ (専従者の数 + 1) の少ない方",
            {"控除前の所得": before, "専従者の数": len(employees)},
            min(row.require_amount(), share),
            rule.reference(row),
            target=target,
        )
        parts.append(part)
    return ctx.total("事業専従者控除の合計", parts, target=target)
