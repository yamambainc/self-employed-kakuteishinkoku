"""税額と、納付または還付の額。"""

from __future__ import annotations

from arithmetic import Ratio, RuleReference
from taxrules import RuleCode, RuleRow, TaxYear, codes

from filing.domain.income_tax.context import Context
from filing.domain.income_tax.errors import UnsupportedError
from filing.domain.income_tax.inputs import CreditKind, IncomeKind, ReturnInput
from filing.domain.income_tax.losses import SEPARATE_ORDER
from filing.domain.income_tax.result import AfterCarryover, Separate, Settlement, Tax

_SEPARATE_KEYS = {
    "general_stock": "GENERAL_STOCK",
    "listed_stock": "LISTED_STOCK",
    "listed_dividend": "LISTED_DIVIDEND",
    "futures": "FUTURES",
}


def calculate_tax(
    ctx: Context, income: AfterCarryover, deductions: int, credit_base: dict[CreditKind, int]
) -> Tax:
    _check_high_income(ctx, income.total)
    taxable, separate = _taxable(ctx, income, deductions)
    comprehensive_tax = ctx.lookup(
        "課税総所得に対する税額", codes.INCOME_TAX_RATE, taxable, target="tax.comprehensive_tax"
    )
    separate_tax = _separate_tax(ctx, separate)
    calculated = ctx.total(
        "税額の合計 = 総合課税と分離課税の税額",
        [comprehensive_tax, separate_tax.sum()] if separate_tax.sum() else [comprehensive_tax],
        target="tax.calculated",
    )
    credit = _dividend_credit(ctx, taxable + separate.sum(), credit_base, calculated)
    base = ctx.step(
        "基準所得税額 = 税額 − 配当控除",
        {"税額": calculated, "配当控除": credit},
        calculated - credit,
        target="tax.after_credits",
    )
    reconstruction = _surtax(
        ctx, "復興特別所得税", codes.RECONSTRUCTION_INCOME_TAX_RATE, base, "tax.reconstruction"
    )
    defense = _surtax(ctx, "防衛特別所得税", codes.DEFENSE_INCOME_TAX_RATE, base, "tax.defense")
    total = ctx.step(
        "所得税と、基準所得税額に掛ける特別所得税の合計",
        {"基準所得税額": base, "復興特別所得税": reconstruction, "防衛特別所得税": defense},
        base + reconstruction + defense,
        target="tax.total",
    )
    return Tax(
        taxable=taxable,
        taxable_separate=separate,
        comprehensive_tax=comprehensive_tax,
        separate_tax=separate_tax,
        calculated=calculated,
        dividend_credit=credit,
        after_credits=base,
        reconstruction=reconstruction,
        defense=defense,
        total=total,
    )


def _check_high_income(ctx: Context, income: int) -> None:
    rule = ctx.rule(codes.HIGH_INCOME_TAX_LIMIT)
    if income > rule.amount():
        raise UnsupportedError("high_income", "特定の基準所得金額の課税の特例には対応していない")


def _taxable(ctx: Context, income: AfterCarryover, deductions: int) -> tuple[int, Separate]:
    """所得控除を総合課税から先に引き、種類ごとに千円未満を切り捨てる。"""
    rule = ctx.rule(codes.TAXABLE_INCOME_ROUNDING)
    rest = deductions

    def subtract(name: str, amount: int, target: str) -> int:
        nonlocal rest
        used = min(rest, amount)
        rest -= used
        if amount == 0:
            return 0
        return ctx.step(
            f"課税所得（{name}） = 所得 − 所得控除",
            {"所得": amount, "所得控除": used},
            rule.round(amount - used),
            rule.reference(),
            target=target,
        )

    taxable = subtract("総合課税", income.comprehensive, "tax.taxable")
    names = {
        "listed_dividend": "上場株式等の配当等",
        "general_stock": "一般株式等の譲渡",
        "listed_stock": "上場株式等の譲渡",
        "futures": "先物取引",
    }
    values = {
        n: subtract(names[n], getattr(income.separate, n), f"tax.taxable_separate.{n}")
        for n in SEPARATE_ORDER
    }
    return taxable, Separate(**values)


def _separate_tax(ctx: Context, taxable: Separate) -> Separate:
    values = {}
    for name, key in _SEPARATE_KEYS.items():
        amount = getattr(taxable, name)
        values[name] = (
            ctx.lookup(
                "分離課税の税額",
                codes.SEPARATE_INCOME_TAX_RATE,
                amount,
                key,
                target=f"tax.separate_tax.{name}",
            )
            if amount
            else 0
        )
    return Separate(**values)


def _dividend_credit(ctx: Context, taxable: int, base: dict[CreditKind, int], tax: int) -> int:
    """課税所得のうち 1,000 万円を超える部分は、投資信託、株式の順に配当が占めるとみなす。"""
    if not any(base.values()):
        return 0
    rule = ctx.rule(codes.DIVIDEND_CREDIT_RATIO)
    boundary = _boundary(rule.at(0, CreditKind.STOCK.value))
    over = max(0, taxable - boundary)
    parts: list[tuple[int, Ratio]] = []
    references: list[RuleReference] = []
    for kind in (CreditKind.INVESTMENT_TRUST, CreditKind.STOCK):
        amount = base.get(kind, 0)
        high = min(amount, over)
        over -= high
        for part, row in (
            (amount - high, rule.at(0, kind.value)),
            (high, rule.at(boundary + 1, kind.value)),
        ):
            if part:
                parts.append((part, row.require_ratio()))
                references.append(rule.reference(row))
    # 率ごとの額を合計してから、1 回だけ丸める
    denominator = 1
    for _, ratio in parts:
        denominator *= ratio.den
    numerator = sum(part * ratio.num * (denominator // ratio.den) for part, ratio in parts)
    credit = rule.round(numerator, denominator)
    return ctx.step(
        "配当控除（税額まで）",
        {
            "株式の配当": base.get(CreditKind.STOCK, 0),
            "投資信託の分配": base.get(CreditKind.INVESTMENT_TRUST, 0),
            "課税所得の合計": taxable,
        },
        min(credit, tax),
        *references,
        target="tax.dividend_credit",
    )


def _boundary(row: RuleRow) -> int:
    if row.upper is None:
        raise ValueError("配当控除の率に、段階の境界が無い")
    return row.upper - 1


def _surtax(ctx: Context, name: str, code: RuleCode[TaxYear], base: int, target: str) -> int:
    rule = ctx.rule_optional(code)
    if rule is None:
        return 0
    row = rule.row()
    ratio = row.require_ratio()
    return ctx.step(
        f"{name} = 基準所得税額 × 税率",
        {"基準所得税額": base},
        rule.round(base * ratio.num, ratio.den),
        rule.reference(row),
        target=target,
    )


def settle(ctx: Context, data: ReturnInput, tax: Tax) -> Settlement:
    incomes = data.other_incomes
    withheld = data.closing.withheld + sum(i.withheld for i in incomes)
    rule = ctx.rule(codes.INCOME_TAX_PAYMENT_ROUNDING)

    def round_payment(amount: int) -> int:
        return rule.round(amount) if amount > 0 else amount

    declared = ctx.step(
        "申告納税額 = 税額 − 源泉徴収税額",
        {"税額": tax.total, "源泉徴収税額": withheld},
        round_payment(tax.total - withheld),
        rule.reference(),
        target="settlement.declared",
    )
    balance = round_payment(declared - data.prepaid)
    ctx.step(
        "納める税金 = 申告納税額 − 予定納税額"
        if balance >= 0
        else "還付される税金 = 予定納税額 − 申告納税額",
        {"申告納税額": declared, "予定納税額": data.prepaid},
        abs(balance),
        rule.reference(),
        target="settlement.payable" if balance >= 0 else "settlement.refundable",
    )
    unpaid = data.closing.unpaid_withheld + sum(i.unpaid_withheld for i in incomes)
    misc = {
        IncomeKind.PUBLIC_PENSION,
        IncomeKind.MISC_BUSINESS,
        IncomeKind.MISC_OTHER,
        IncomeKind.OCCASIONAL,
        *(IncomeKind(key) for key in _SEPARATE_KEYS.values() if key != "LISTED_DIVIDEND"),
    }
    return Settlement(
        withheld=withheld,
        declared=declared,
        prepaid=data.prepaid,
        payable=max(0, balance),
        refundable=max(0, -balance),
        misc_and_occasional_withheld=sum(i.withheld for i in incomes if i.kind in misc),
        unpaid_withheld=unpaid if declared < 0 else 0,
    )
