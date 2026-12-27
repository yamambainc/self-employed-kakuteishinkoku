"""親族が、どの控除の対象になるかの判定。"""

from __future__ import annotations

from taxrules import codes

from filing.domain.income_tax.ages import age_at_year_end
from filing.domain.income_tax.context import Context, Rules
from filing.domain.income_tax.inputs import FamilyMember, Relation, ReturnInput

# 特定扶養控除と特定親族特別控除の対象になる年齢
SPECIFIC_AGES = range(19, 23)


def is_dependent(ctx: Context, member: FamilyMember) -> bool:
    """同一生計配偶者または扶養親族か。事業専従者は当たらない。"""
    limit = ctx.rule(codes.DEPENDENT_INCOME_LIMIT).amount("DEPENDENT")
    return not member.family_employee and member.income <= limit


def specific_relative_deduction(ctx: Context, member: FamilyMember) -> int:
    """特定親族特別控除の額。受けられない親族では 0。"""
    if (
        member.relation is Relation.SPOUSE
        or member.family_employee
        or is_dependent(ctx, member)
        or age_at_year_end(member.birth_date, ctx.year) not in SPECIFIC_AGES
    ):
        return 0
    return ctx.rule(codes.SPECIFIC_RELATIVE_DEDUCTION).calculate(member.income)


def listed_family(data: ReturnInput, rules: Rules) -> tuple[frozenset[int], dict[int, int]]:
    """申告書に書く家族の番号。同一生計配偶者と扶養親族（16 歳未満を含む）、特定親族と控除の額。"""
    ctx = Context(data.year, rules)
    return (
        frozenset(i for i, m in enumerate(data.family) if is_dependent(ctx, m)),
        {
            i: amount
            for i, m in enumerate(data.family)
            if (amount := specific_relative_deduction(ctx, m))
        },
    )
