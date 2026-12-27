"""事業以外の所得と、損益通算。"""

from __future__ import annotations

from dataclasses import dataclass

from taxrules import codes

from filing.domain.income_tax.ages import age_at_year_end
from filing.domain.income_tax.business import BusinessIncome, calculate_business
from filing.domain.income_tax.context import Context
from filing.domain.income_tax.family import is_dependent
from filing.domain.income_tax.inputs import (
    CreditKind,
    Disability,
    IncomeKind,
    OtherIncome,
    Relation,
    ReturnInput,
)
from filing.domain.income_tax.result import Incomes, Netting

PENSION_AGE = 65
YOUNG_DEPENDENT_AGE = 23


@dataclass(frozen=True)
class IncomeStage:
    incomes: Incomes
    netting: Netting
    listed_loss: int
    """配当と通算しても残った、繰り越せる上場株式等の譲渡損失。"""
    futures_loss: int
    dividend_credit_base: dict[CreditKind, int]


def _net(incomes: tuple[OtherIncome, ...], kind: IncomeKind) -> int:
    return sum(i.revenue - i.expense for i in incomes if i.kind is kind)


def _revenue(incomes: tuple[OtherIncome, ...], kind: IncomeKind) -> int:
    return sum(i.revenue for i in incomes if i.kind is kind)


def calculate_incomes(ctx: Context, data: ReturnInput) -> IncomeStage:
    others = data.other_incomes
    business = calculate_business(ctx, data, _real_estate(ctx, others))
    interest = _net(others, IncomeKind.INTEREST)
    dividend = max(0, _net(others, IncomeKind.DIVIDEND))
    short, long, occasional, transfer_loss = _transfers(ctx, others)
    misc_business = _net(others, IncomeKind.MISC_BUSINESS)
    misc_other = _net(others, IncomeKind.MISC_OTHER)
    general_stock = max(0, _net(others, IncomeKind.GENERAL_STOCK))
    listed_stock, listed_dividend, listed_loss = _listed(ctx, others)
    futures = _net(others, IncomeKind.FUTURES)
    separate = general_stock + listed_stock + listed_dividend + max(0, futures)

    salary_revenue = _revenue(others, IncomeKind.SALARY)
    salary = _salary(ctx, data, salary_revenue)

    def netting(salary_income: int, misc: int, except_pension: int) -> Netting:
        ordinary = (
            business.business + business.real_estate + interest + dividend + salary_income + misc
        )
        return _offset(
            ctx, ordinary, short, long, occasional, transfer_loss, separate, except_pension
        )

    except_pension = netting(salary, max(0, misc_business + misc_other), 0).total_income
    pension = _pension(ctx, data, except_pension)
    salary = _adjust_salary(ctx, salary, _salary_pension_adjustment(ctx, salary_revenue, pension))
    misc = max(0, pension + misc_business + misc_other)
    result = netting(salary, misc, except_pension)
    _record_netting(ctx, result)
    return IncomeStage(
        incomes=_incomes(
            business,
            business_revenue=data.closing.revenue,
            interest=interest,
            dividend=dividend,
            salary=salary,
            public_pension=pension,
            misc_business=misc_business,
            misc_other=misc_other,
            misc=misc,
            transfer=(short, long, occasional),
            general_stock=general_stock,
            listed=(listed_stock, listed_dividend),
            futures=max(0, futures),
        ),
        netting=result,
        listed_loss=listed_loss,
        futures_loss=max(0, -futures),
        dividend_credit_base=_credit_base(others, dividend),
    )


def _incomes(
    business: BusinessIncome,
    *,
    business_revenue: int,
    interest: int,
    dividend: int,
    salary: int,
    public_pension: int,
    misc_business: int,
    misc_other: int,
    misc: int,
    transfer: tuple[int, int, int],
    general_stock: int,
    listed: tuple[int, int],
    futures: int,
) -> Incomes:
    return Incomes(
        business_revenue=business_revenue,
        business=business.business,
        real_estate=business.real_estate,
        interest=interest,
        dividend=dividend,
        salary=salary,
        public_pension=public_pension,
        misc_business=misc_business,
        misc_other=misc_other,
        misc=misc,
        transfer_short=transfer[0],
        transfer_long=transfer[1],
        occasional=transfer[2],
        general_stock=general_stock,
        listed_stock=listed[0],
        listed_dividend=listed[1],
        futures=futures,
        blue_special_deduction=business.blue_deduction,
        blue_special_deduction_real_estate=business.blue_deduction_real_estate,
        blue_special_deduction_limit=business.blue_deduction_limit,
        white_family_deduction=business.white_family_deduction,
    )


def _real_estate(ctx: Context, others: tuple[OtherIncome, ...]) -> int:
    income = _net(others, IncomeKind.REAL_ESTATE)
    if income >= 0:
        return income
    interest = sum(i.land_loan_interest for i in others if i.kind is IncomeKind.REAL_ESTATE)
    return ctx.step(
        "不動産所得の赤字から、土地の取得のための借入金の利子に当たる部分を除く",
        {"赤字": income, "土地の借入金の利子": interest},
        min(0, income + interest),
        target="incomes.real_estate",
    )


def _salary(ctx: Context, data: ReturnInput, revenue: int) -> int:
    if revenue == 0:
        return 0
    income = ctx.lookup("給与所得の金額", codes.SALARY_INCOME, revenue, target="incomes.salary")
    rule = ctx.rule(codes.SALARY_INCOME_ADJUSTMENT)
    floor = rule.amount("SALARY_FLOOR")
    if revenue <= floor or not _has_adjusted_family(ctx, data):
        return income
    ratio = rule.ratio("SALARY_RATIO")
    base = min(revenue, rule.amount("SALARY_CAP")) - floor
    return _adjust_salary(
        ctx,
        income,
        ctx.step(
            "所得金額調整控除（特別障害者または 23 歳未満の扶養親族など）",
            {"収入": revenue, "対象の額": base},
            rule.round(base * ratio.num, ratio.den),
            rule.reference(rule.row("SALARY_RATIO")),
            target="incomes.salary",
        ),
    )


def _adjust_salary(ctx: Context, income: int, adjustment: int) -> int:
    if adjustment == 0:
        return income
    return ctx.step(
        "給与所得 = 給与所得の金額 − 所得金額調整控除",
        {"給与所得の金額": income, "所得金額調整控除": adjustment},
        income - adjustment,
        target="incomes.salary",
    )


def _has_adjusted_family(ctx: Context, data: ReturnInput) -> bool:
    if data.taxpayer.disability is Disability.SPECIAL:
        return True
    members = [m for m in data.family if is_dependent(ctx, m)]
    return any(
        m.disability is Disability.SPECIAL
        or (
            m.relation is not Relation.SPOUSE
            and age_at_year_end(m.birth_date, data.year) < YOUNG_DEPENDENT_AGE
        )
        for m in members
    )


def _salary_pension_adjustment(ctx: Context, salary_revenue: int, pension: int) -> int:
    if salary_revenue == 0 or pension <= 0:
        return 0
    rule = ctx.rule(codes.SALARY_INCOME_ADJUSTMENT)
    cap = rule.amount("PENSION_COMBINED_CAP")
    # 比べる給与所得は、もう 1 つの所得金額調整控除を引く前の額とする
    salary = ctx.rule(codes.SALARY_INCOME).calculate(salary_revenue)
    combined = min(salary, cap) + min(pension, cap)
    return ctx.step(
        "所得金額調整控除（給与と公的年金等の両方がある人）",
        {"給与所得": salary, "公的年金等の雑所得": pension},
        max(0, combined - rule.amount("PENSION_COMBINED_FLOOR")),
        rule.reference(rule.row("PENSION_COMBINED_CAP")),
        target="incomes.salary",
    )


def _pension(ctx: Context, data: ReturnInput, other_total_income: int) -> int:
    revenue = _revenue(data.other_incomes, IncomeKind.PUBLIC_PENSION)
    if revenue == 0:
        return 0
    old = age_at_year_end(data.taxpayer.birth_date, data.year) >= PENSION_AGE
    key = "AGE_65_OR_OVER" if old else "UNDER_65"
    target = "incomes.public_pension"
    base = ctx.lookup(
        "公的年金等の雑所得（加算の前）", codes.PUBLIC_PENSION_INCOME, revenue, key, target=target
    )
    addition = ctx.lookup(
        "公的年金等の雑所得に足す額",
        codes.PUBLIC_PENSION_INCOME_ADDITION,
        other_total_income,
        target=target,
    )
    return ctx.step(
        "公的年金等の雑所得 = 加算の前の額 + 足す額（赤字は 0）",
        {"加算の前の額": base, "足す額": addition},
        max(0, base + addition),
        target=target,
    )


def _transfers(ctx: Context, others: tuple[OtherIncome, ...]) -> tuple[int, int, int, int]:
    """総合課税の譲渡と一時。特別控除と、互いの通算の後の額と、残った譲渡損失を返す。"""
    short = _net(others, IncomeKind.TRANSFER_SHORT)
    long = _net(others, IncomeKind.TRANSFER_LONG)
    occasional = max(0, _net(others, IncomeKind.OCCASIONAL))
    if short == long == occasional == 0:
        return 0, 0, 0, 0
    if short < 0 < long:
        short, long = min(0, short + long), max(0, short + long)
    elif long < 0 < short:
        short, long = max(0, short + long), min(0, short + long)
    loss = -min(0, short) - min(0, long)
    short, long = max(0, short), max(0, long)

    rule = ctx.rule(codes.SPECIAL_INCOME_DEDUCTION)
    limit = rule.amount("TRANSFER")
    from_short = min(short, limit)
    from_long = min(long, limit - from_short)
    from_occasional = min(occasional, rule.amount("OCCASIONAL"))
    ctx.step(
        "特別控除 = 譲渡（短期から先に引く）と一時のそれぞれの上限まで",
        {"短期": short, "長期": long, "一時": occasional},
        from_short + from_long + from_occasional,
        rule.reference(rule.row("TRANSFER")),
        rule.reference(rule.row("OCCASIONAL")),
        target="netting.transfer_and_occasional",
    )
    occasional -= from_occasional
    offset = min(loss, occasional)
    return short - from_short, long - from_long, occasional - offset, loss - offset


def _listed(ctx: Context, others: tuple[OtherIncome, ...]) -> tuple[int, int, int]:
    """上場株式等の譲渡と、申告分離課税の配当。通算の後の額と、繰り越せる損失を返す。"""
    stock = _net(others, IncomeKind.LISTED_STOCK)
    dividend = max(0, _net(others, IncomeKind.LISTED_DIVIDEND))
    if stock >= 0:
        return stock, dividend, 0
    through_broker = sum(
        i.revenue - i.expense
        for i in others
        if i.kind is IncomeKind.LISTED_STOCK and i.through_broker
    )
    loss = min(-stock, max(0, -through_broker))
    offset = min(loss, dividend)
    rest = ctx.step(
        "上場株式等の配当所得等 = 配当所得等 − 譲渡損失（配当所得等まで）",
        {"配当所得等": dividend, "譲渡損失": loss},
        dividend - offset,
        target="incomes.listed_dividend",
    )
    return 0, rest, loss - offset


def _offset(
    ctx: Context,
    ordinary: int,
    short: int,
    long: int,
    occasional: int,
    transfer_loss: int,
    separate: int,
    except_pension: int,
) -> Netting:
    """経常所得と、譲渡と一時の間の損益通算。"""
    if ordinary < 0:
        rest = -ordinary
        amounts = []
        for amount in (short, long, occasional):
            used = min(rest, amount)
            rest -= used
            amounts.append(amount - used)
        short, long, occasional = amounts
        ordinary = -rest
    elif transfer_loss:
        used = min(transfer_loss, ordinary)
        ordinary -= used
        transfer_loss -= used
    rule = ctx.rule(codes.HALF_TAXATION_RATIO)
    half = rule.ratio()
    combined = short + rule.round((long + occasional) * half.num, half.den)
    balance = ordinary + combined - transfer_loss
    total = max(0, balance)
    return Netting(
        ordinary=ordinary,
        transfer_short=short,
        transfer_long=long,
        occasional=occasional,
        transfer_and_occasional=combined,
        total=total,
        net_loss=max(0, -balance),
        total_income=total + separate,
        total_income_except_pension=except_pension,
    )


def _record_netting(ctx: Context, netting: Netting) -> None:
    half = ctx.rule(codes.HALF_TAXATION_RATIO)
    ctx.step(
        "総合譲渡・一時 = 短期 + (長期 + 一時) × 1/2",
        {
            "短期": netting.transfer_short,
            "長期": netting.transfer_long,
            "一時": netting.occasional,
        },
        netting.transfer_and_occasional,
        half.reference(half.row()),
        target="netting.transfer_and_occasional",
    )
    ctx.step(
        "損益通算の後の所得の合計（赤字は純損失）",
        {
            "経常所得": netting.ordinary,
            "総合譲渡・一時": netting.transfer_and_occasional,
            "純損失": netting.net_loss,
        },
        netting.total,
        target="netting.total",
    )


def _credit_base(others: tuple[OtherIncome, ...], dividend: int) -> dict[CreditKind, int]:
    """配当控除の対象の配当所得。損益通算の前の額とし、配当所得の合計を超えない。"""
    rest = dividend
    base = {}
    for kind in (CreditKind.STOCK, CreditKind.INVESTMENT_TRUST):
        net = sum(
            i.revenue - i.expense
            for i in others
            if i.kind is IncomeKind.DIVIDEND and i.credit is kind
        )
        base[kind] = min(rest, max(0, net))
        rest -= base[kind]
    return base
