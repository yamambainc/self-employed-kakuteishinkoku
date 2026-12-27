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


def is_specific_relative(ctx: Context, member: FamilyMember) -> bool:
    """特定親族特別控除を受けられる親族か。"""
    if (
        member.relation is Relation.SPOUSE
        or member.family_employee
        or is_dependent(ctx, member)
        or age_at_year_end(member.birth_date, ctx.year) not in SPECIFIC_AGES
    ):
        return False
    return ctx.rule(codes.SPECIFIC_RELATIVE_DEDUCTION).calculate(member.income) > 0


def listed_family(data: ReturnInput, rules: Rules) -> tuple[frozenset[int], frozenset[int]]:
    """申告書に書く家族の番号。同一生計配偶者と扶養親族（16 歳未満を含む）、特定親族の順に返す。"""
    ctx = Context(data.year, rules)
    return (
        frozenset(i for i, m in enumerate(data.family) if is_dependent(ctx, m)),
        frozenset(i for i, m in enumerate(data.family) if is_specific_relative(ctx, m)),
    )
