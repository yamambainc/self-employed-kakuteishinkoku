"""所得控除。合計所得金額と総所得金額等が決まった後に計算する。"""

from __future__ import annotations

from taxrules import RuleSet, codes

from filing.domain.income_tax.ages import age_at_year_end
from filing.domain.income_tax.context import Context
from filing.domain.income_tax.family import is_dependent
from filing.domain.income_tax.inputs import (
    Declared,
    Disability,
    FamilyMember,
    PremiumKind,
    Relation,
    ReturnInput,
)
from filing.domain.income_tax.result import Deductions

DEPENDENT_AGE = 16
SPECIFIC_AGES = range(19, 23)
ELDERLY_AGE = 70
CHILD_AGE_FOR_LIFE_INSURANCE = 23


def calculate_deductions(
    ctx: Context, data: ReturnInput, total_income: int, income_after_carryover: int
) -> Deductions:
    """total_income は合計所得金額、income_after_carryover は総所得金額等。"""
    premiums = data.payments.premiums
    spouse, special = _spouse(ctx, data, total_income)
    found = Deductions(
        social_insurance=_whole(
            ctx, premiums, PremiumKind.SOCIAL_INSURANCE, "deductions.social_insurance"
        ),
        mutual_aid=_whole(ctx, premiums, PremiumKind.MUTUAL_AID, "deductions.mutual_aid"),
        life_insurance=_life_insurance(ctx, data),
        earthquake_insurance=_earthquake_insurance(ctx, premiums),
        widow_or_single_parent=_widow_or_single_parent(ctx, data, total_income),
        student_and_disability=ctx.total(
            "勤労学生控除と障害者控除の合計",
            [*_student(ctx, data, total_income), *_disability(ctx, data)],
            target="deductions.student_and_disability",
        ),
        spouse=spouse,
        dependent=_dependents(ctx, data),
        specific_relative=_specific_relatives(ctx, data),
        basic=ctx.lookup(
            "基礎控除", codes.BASIC_DEDUCTION, total_income, target="deductions.basic"
        ),
        casualty=_casualty(ctx, data, income_after_carryover),
        medical=_medical(ctx, data, income_after_carryover),
        donation=_donation(ctx, premiums, income_after_carryover),
        special_spouse=special,
    )
    inputs = {"雑損控除、医療費控除、寄附金控除の前の合計": found.subtotal}
    inputs |= {
        "雑損控除": found.casualty,
        "医療費控除": found.medical,
        "寄附金控除": found.donation,
    }
    ctx.step("所得控除の合計", inputs, found.total, target="deductions.total")
    return found


def _whole(ctx: Context, premiums: dict[PremiumKind, int], kind: PremiumKind, target: str) -> int:
    paid = premiums.get(kind, 0)
    if paid == 0:
        return 0
    return ctx.step("支払った額の全額", {"支払った額": paid}, paid, target=target)


def _amount(ctx: Context, formula: str, rule: RuleSet, key: str, target: str) -> int:
    row = rule.row(key)
    amount = row.require_amount()
    return ctx.step(formula, {"区分": key}, amount, rule.reference(row), target=target)


# 配偶者と親族


def _spouse(ctx: Context, data: ReturnInput, total_income: int) -> tuple[int, bool]:
    spouses = [m for m in data.family if m.relation is Relation.SPOUSE]
    if not spouses or spouses[0].family_employee:
        return 0, False
    spouse = spouses[0]
    limits = ctx.rule(codes.SPOUSE_DEDUCTION_TAXPAYER_LIMIT)
    band = next(
        (
            row.key1
            for row in sorted(limits.rows, key=lambda r: r.require_amount())
            if total_income <= row.require_amount()
        ),
        "OVER_10M",
    )
    old = age_at_year_end(spouse.birth_date, data.year) >= ELDERLY_AGE
    amount = ctx.lookup(
        "配偶者控除または配偶者特別控除",
        codes.SPOUSE_DEDUCTION,
        spouse.income,
        "ELDERLY" if old else "GENERAL",
        band,
        target="deductions.spouse",
    )
    return amount, amount > 0 and not is_dependent(ctx, spouse)


def _relatives(data: ReturnInput) -> list[FamilyMember]:
    return [m for m in data.family if m.relation is not Relation.SPOUSE]


def dependent_key(member: FamilyMember, year: int) -> str | None:
    """扶養控除の区分。16 歳未満は None。"""
    age = age_at_year_end(member.birth_date, year)
    if age < DEPENDENT_AGE:
        return None
    if age in SPECIFIC_AGES:
        return "SPECIFIC"
    if age < ELDERLY_AGE:
        return "GENERAL"
    if member.relation is Relation.PARENT and member.lives_together:
        return "ELDERLY_LIVING_TOGETHER"
    return "ELDERLY"


def _dependents(ctx: Context, data: ReturnInput) -> int:
    rule = ctx.rule(codes.DEPENDENT_DEDUCTION)
    keys = [dependent_key(m, data.year) for m in _relatives(data) if is_dependent(ctx, m)]
    target = "deductions.dependent"
    amounts = [_amount(ctx, "扶養控除", rule, key, target) for key in keys if key]
    return ctx.total("扶養控除の合計", amounts, target=target)


def _specific_relatives(ctx: Context, data: ReturnInput) -> int:
    target = "deductions.specific_relative"
    amounts = [
        ctx.lookup("特定親族特別控除", codes.SPECIFIC_RELATIVE_DEDUCTION, m.income, target=target)
        for m in _relatives(data)
        if not m.family_employee
        and not is_dependent(ctx, m)
        and age_at_year_end(m.birth_date, data.year) in SPECIFIC_AGES
    ]
    return ctx.total("特定親族特別控除の合計", amounts, target=target)


# 本人などの事情


def _widow_or_single_parent(ctx: Context, data: ReturnInput, total_income: int) -> int:
    found = data.taxpayer.declared & {Declared.SINGLE_PARENT, Declared.WIDOW}
    for declared in found:
        limit = ctx.rule(codes.PERSONAL_DEDUCTION_INCOME_LIMIT).amount(declared.value)
        if total_income <= limit:
            rule = ctx.rule(codes.PERSONAL_DEDUCTION)
            return _amount(
                ctx,
                "寡婦控除またはひとり親控除",
                rule,
                declared.value,
                "deductions.widow_or_single_parent",
            )
    return 0


def _student(ctx: Context, data: ReturnInput, total_income: int) -> list[int]:
    key = Declared.WORKING_STUDENT
    if key not in data.taxpayer.declared:
        return []
    if total_income > ctx.rule(codes.DEPENDENT_INCOME_LIMIT).amount(key.value):
        return []
    rule = ctx.rule(codes.PERSONAL_DEDUCTION)
    target = "deductions.student_and_disability"
    return [_amount(ctx, "勤労学生控除", rule, key.value, target)]


def _disability(ctx: Context, data: ReturnInput) -> list[int]:
    keys = []
    if data.taxpayer.disability is Disability.GENERAL:
        keys.append("DISABLED")
    elif data.taxpayer.disability is Disability.SPECIAL:
        keys.append("SPECIAL_DISABLED")
    for member in data.family:
        if member.disability is Disability.NONE or not is_dependent(ctx, member):
            continue
        if member.disability is Disability.GENERAL:
            keys.append("DISABLED")
        elif member.lives_together:
            keys.append("SPECIAL_DISABLED_LIVING_TOGETHER")
        else:
            keys.append("SPECIAL_DISABLED")
    rule = ctx.rule(codes.PERSONAL_DEDUCTION)
    target = "deductions.student_and_disability"
    return [_amount(ctx, "障害者控除", rule, key, target) for key in keys]


# 保険料


def _life_insurance(ctx: Context, data: ReturnInput) -> int:
    target = "deductions.life_insurance"
    premiums = data.payments.premiums
    limits = ctx.rule(codes.LIFE_INSURANCE_DEDUCTION_LIMIT)
    table = ctx.rule(codes.LIFE_INSURANCE_DEDUCTION)
    raised = any(row.key1 == "NEW_LIFE_WITH_CHILD" for row in table.rows) and any(
        is_dependent(ctx, m)
        and age_at_year_end(m.birth_date, data.year) < CHILD_AGE_FOR_LIFE_INSURANCE
        for m in _relatives(data)
    )

    def one(name: str, kind: PremiumKind, key: str) -> int:
        paid = premiums.get(kind, 0)
        if paid == 0:
            return 0
        formula = f"生命保険料控除（{name}）"
        return ctx.lookup(formula, codes.LIFE_INSURANCE_DEDUCTION, paid, key, target=target)

    def both(name: str, new: int, old: int, limit_key: str) -> int:
        """新旧の両方があるときは、合計の上限と、旧だけの額の有利な方。"""
        if not new or not old:
            return new + old
        row = limits.row(limit_key)
        return ctx.step(
            f"生命保険料控除（{name}）の新旧の合計",
            {"新契約": new, "旧契約": old},
            max(old, min(new + old, row.require_amount())),
            limits.reference(row),
            target=target,
        )

    life = both(
        "一般",
        one("新生命保険", PremiumKind.LIFE_NEW, "NEW_LIFE_WITH_CHILD" if raised else "NEW"),
        one("旧生命保険", PremiumKind.LIFE_OLD, "OLD"),
        "NEW_AND_OLD_LIFE_WITH_CHILD" if raised else "NEW_AND_OLD",
    )
    pension = both(
        "個人年金",
        one("新個人年金", PremiumKind.PENSION_NEW, "NEW"),
        one("旧個人年金", PremiumKind.PENSION_OLD, "OLD"),
        "NEW_AND_OLD",
    )
    care = one("介護医療保険", PremiumKind.MEDICAL_CARE, "NEW")
    if not (life or pension or care):
        return 0
    row = limits.row("TOTAL")
    return ctx.step(
        "生命保険料控除 = 3 つの区分の合計（上限まで）",
        {"一般": life, "個人年金": pension, "介護医療": care},
        min(life + pension + care, row.require_amount()),
        limits.reference(row),
        target=target,
    )


def _earthquake_insurance(ctx: Context, premiums: dict[PremiumKind, int]) -> int:
    earthquake = premiums.get(PremiumKind.EARTHQUAKE, 0)
    long_term = premiums.get(PremiumKind.OLD_LONG_TERM, 0)
    if not (earthquake or long_term):
        return 0
    code = codes.EARTHQUAKE_INSURANCE_DEDUCTION
    target = "deductions.earthquake_insurance"
    first = ctx.lookup("地震保険料控除（地震保険）", code, earthquake, "EARTHQUAKE", target=target)
    second = ctx.lookup(
        "地震保険料控除（旧長期損害保険）", code, long_term, "OLD_LONG_TERM", target=target
    )
    limits = ctx.rule(codes.EARTHQUAKE_INSURANCE_DEDUCTION_LIMIT)
    return ctx.step(
        "地震保険料控除 = 2 つの合計（上限まで）",
        {"地震保険": first, "旧長期損害保険": second},
        min(first + second, limits.amount()),
        limits.reference(limits.row()),
        target=target,
    )


# 総所得金額等で変わる控除


def _casualty(ctx: Context, data: ReturnInput, income: int) -> int:
    casualty = data.payments.casualty
    if casualty is None:
        return 0
    net = max(0, casualty.loss - casualty.reimbursed)
    related = min(net, casualty.disaster_related)
    rule = ctx.rule(codes.CASUALTY_LOSS_DEDUCTION)
    ratio = rule.ratio("INCOME_RATIO")
    threshold = rule.round(income * ratio.num, ratio.den)
    floor = rule.amount("DISASTER_FLOOR_AMOUNT")
    return ctx.step(
        "雑損控除 = 差引損失額 − 総所得金額等 × 10% と、災害関連支出 − 5 万円の多い方",
        {"差引損失額": net, "災害関連支出": related, "総所得金額等": income},
        max(0, net - threshold, related - floor),
        rule.reference(rule.row("INCOME_RATIO")),
        rule.reference(rule.row("DISASTER_FLOOR_AMOUNT")),
        target="deductions.casualty",
    )


def _medical(ctx: Context, data: ReturnInput, income: int) -> int:
    medical = data.payments.medical
    if medical is None:
        return 0
    net = max(0, medical.paid - medical.reimbursed)
    if medical.self_medication:
        rule = ctx.rule(codes.SELF_MEDICATION_DEDUCTION)
        floor = rule.amount("FLOOR_AMOUNT")
        name = "セルフメディケーション税制 = 差引額 − 定額（上限まで）"
    else:
        rule = ctx.rule(codes.MEDICAL_EXPENSE_DEDUCTION)
        ratio = rule.ratio("FLOOR_INCOME_RATIO")
        floor = min(rule.amount("FLOOR_AMOUNT"), rule.round(income * ratio.num, ratio.den))
        name = "医療費控除 = 差引額 − 10 万円と総所得金額等 × 5% の少ない方（上限まで）"
    return ctx.step(
        name,
        {"差引額": net, "総所得金額等": income, "引く額": floor},
        min(max(0, net - floor), rule.amount("LIMIT")),
        rule.reference(rule.row("FLOOR_AMOUNT")),
        rule.reference(rule.row("LIMIT")),
        target="deductions.medical",
    )


def _donation(ctx: Context, premiums: dict[PremiumKind, int], income: int) -> int:
    paid = premiums.get(PremiumKind.DONATION, 0)
    if paid == 0:
        return 0
    rule = ctx.rule(codes.DONATION_DEDUCTION)
    ratio = rule.ratio("INCOME_RATIO")
    base = min(paid, rule.round(income * ratio.num, ratio.den))
    return ctx.step(
        "寄附金控除 = 寄附金と総所得金額等 × 40% の少ない方 − 2,000 円",
        {"寄附金": paid, "総所得金額等": income},
        max(0, base - rule.amount("FLOOR_AMOUNT")),
        rule.reference(rule.row("INCOME_RATIO")),
        rule.reference(rule.row("FLOOR_AMOUNT")),
        target="deductions.donation",
    )
