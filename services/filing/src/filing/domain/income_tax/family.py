"""親族が、どの控除の対象になるかの判定。"""

from __future__ import annotations

from taxrules import codes

from filing.domain.income_tax.context import Context
from filing.domain.income_tax.inputs import FamilyMember


def is_dependent(ctx: Context, member: FamilyMember) -> bool:
    """同一生計配偶者または扶養親族か。事業専従者は当たらない。"""
    limit = ctx.rule(codes.DEPENDENT_INCOME_LIMIT).amount("DEPENDENT")
    return not member.family_employee and member.income <= limit
