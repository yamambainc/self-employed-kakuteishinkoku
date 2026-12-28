"""方法ごとの、控除対象仕入税額。"""

from __future__ import annotations

from collections.abc import Mapping
from itertools import combinations

from arithmetic import Ratio
from taxrules import RuleSet, TaxYear, codes

from books.domain.consumption_tax.lines import Group, Totaled
from books.domain.consumption_tax.model import (
    ConsumptionTaxInputError,
    PurchaseColumn,
    Rate,
    RateColumn,
    Rules,
    SimplifiedDetail,
    SimplifiedFormula,
    StandardDetail,
    Trace,
    percent,
)


def label(rate: Rate) -> str:
    return f"{rate.national / 100:g}%"


def net_sales(group: Group, rate: Rate, rounding: RuleSet) -> int:
    gross = sum(group.sales.values()) - sum(group.returns.values())
    return rounding.round(gross * 10_000, rate.gross)


# 本則課税


def standard_detail(totaled: Totaled, rounding: RuleSet, trace: Trace) -> StandardDetail:
    purchases = {}
    for rate, group in totaled.groups.items():
        name = label(rate)
        tax = trace.step(
            f"課税仕入れに係る消費税額（{name}） = 税込の仕入 × {name} ÷ {rate.gross / 100:g}%",
            {"税込の仕入": group.purchases},
            rounding.round(group.purchases * rate.national, rate.gross),
            rounding.reference(),
            target=f"columns.{name}.credit",
        )
        transitional = 0
        if group.transitional:
            transitional = trace.step(
                f"経過措置の仕入れに係る消費税額（{name}）",
                {
                    f"控除割合 {num}/{den} の税込の仕入": amount
                    for (num, den), amount in group.transitional.items()
                },
                _reduced_tax(group.transitional, rate, rounding),
                rounding.reference(),
                target=f"columns.{name}.credit",
            )
        column = PurchaseColumn(
            gross=group.purchases,
            tax=tax,
            transitional_gross=sum(group.transitional.values()),
            transitional_tax=transitional,
            inventory_tax=_reduced_tax(group.inventory, rate, rounding),
        )
        purchases[rate] = column
        # 足す額が 0 でも、経過措置の行を最後にすると、それが控除の額に見える
        if group.transitional or column.inventory_tax or tax < 0:
            trace.step(
                f"控除対象仕入税額（{name}） = 合計（負の額は、控除過大調整税額として売上税額に足す）",
                {
                    "課税仕入れ": tax,
                    "経過措置の仕入れ": transitional,
                    "棚卸資産の調整": column.inventory_tax,
                },
                max(0, column.total),
                target=f"columns.{name}.credit",
            )
    return StandardDetail(
        purchases=purchases,
        net_sales={r: net_sales(g, r, rounding) for r, g in totaled.groups.items()},
        export_sales=totaled.export_sales,
        exempt_sales=totaled.exempt_sales,
    )


def _reduced_tax(amounts: Mapping[tuple[int, int], int], rate: Rate, rounding: RuleSet) -> int:
    """割合ごとの税額を合計してから、1 回だけ丸める。"""
    denominator = 1
    for _, den in amounts:
        denominator *= den
    numerator = sum(amount * num * (denominator // den) for (num, den), amount in amounts.items())
    return rounding.round(numerator * rate.national, rate.gross * denominator)


def has_full_credit(detail: StandardDetail, year: int, months: int, rules: Rules) -> bool:
    """仕入税額の全額を控除できるか。課税期間が 1 年に満たなければ、売上を 1 年分に直す。"""
    rule = rules.find(codes.FULL_INPUT_CREDIT_CONDITION, TaxYear(year))
    if detail.taxable_sales * 12 > rule.amount("TAXABLE_SALES") * months:
        return False
    ratio = rule.ratio("TAXABLE_SALES_RATIO")
    # 売上が無い年は、課税売上割合を 0 とみなす
    return detail.total_sales > 0 and (
        detail.taxable_sales * ratio.den >= detail.total_sales * ratio.num
    )


# 簡易課税


def simplified_detail(
    totaled: Totaled,
    columns: Mapping[Rate, RateColumn],
    year: int,
    rules: Rules,
    rounding: RuleSet,
    trace: Trace,
) -> SimplifiedDetail:
    rule = rules.find(codes.DEEMED_PURCHASE_RATIO, TaxYear(year))
    net = _net_by_category(totaled, rule)
    sales = {key: rounding.round(gross * 10_000, key[0].gross) for key, gross in net.items()}
    # 返品などが売上を超えた区分の税額は、税率ごとに 0 とする
    taxes = {
        key: max(0, rounding.round(gross * key[0].national, key[0].gross))
        for key, gross in net.items()
    }
    categories = sorted({c for _, c in net})
    totals = {c: sum(v for (_, k), v in sales.items() if k == c) for c in categories}
    all_sales = sum(net_sales(group, rate, rounding) for rate, group in totaled.groups.items())
    condition = rule.ratio("MAJOR_TYPE_CONDITION")
    only = categories[0] if len(categories) == 1 else None

    def is_major(chosen: tuple[int, ...]) -> bool:
        part = sum(totals[c] for c in chosen)
        return all_sales > 0 and part * condition.den >= all_sales * condition.num

    options: list[tuple[int, ...]] = [()]
    if len(categories) > 1:
        options += [(c,) for c in categories if is_major((c,))]
    if len(categories) > 2:
        options += [pair for pair in combinations(categories, 2) if is_major(pair)]
    formulas = tuple(
        SimplifiedFormula(
            chosen,
            {
                rate: _deemed_credit(
                    rate, totaled.groups[rate], columns[rate], chosen, only, taxes, rule, rounding
                )
                for rate in totaled.groups
            },
        )
        for chosen in options
    )
    # 税率ごとに違う式は選べないので、合計が最も大きい式を使う
    best = max(formulas, key=lambda f: f.total)
    trace.step(
        "みなし仕入率による控除 = 使える式のうち、合計が最も大きいもの",
        {_formula_name(f): f.total for f in formulas},
        best.total,
        *(rule.reference(rule.row(f"TYPE_{c}")) for c in categories),
        target="totals.credit",
    )
    return SimplifiedDetail(
        net_sales={r: net_sales(g, r, rounding) for r, g in totaled.groups.items()},
        sales_by_category=sales,
        tax_by_category=taxes,
        export_sales=totaled.export_sales,
        formulas=formulas,
        chosen=best,
    )


def _formula_name(formula: SimplifiedFormula) -> str:
    if not formula.categories:
        return "原則"
    return "、".join(f"第{c}種" for c in formula.categories) + "が 75% 以上"


def _net_by_category(totaled: Totaled, rule: RuleSet) -> dict[tuple[Rate, int], int]:
    """事業区分ごとの、返品と値引きを引いた税込の売上。

    区分していない売上は最も低い率、区分していない返品は最も高い率の事業とみなす。
    """
    # 訂正などで差し引き 0 円になった区分は、行っている事業に数えない
    known = {
        category
        for group in totaled.groups.values()
        for part in (group.sales, group.returns)
        for category, gross in part.items()
        if category is not None and gross
    }
    sold = any(any(g.sales.values()) or any(g.returns.values()) for g in totaled.groups.values())
    if sold and not known:
        raise ConsumptionTaxInputError("simplified_category", "売上の事業区分が 1 つも無い")

    def rate_of(category: int) -> Ratio:
        return rule.ratio(f"TYPE_{category}")

    ordered = sorted(known, key=lambda c: (rate_of(c).num, -c))
    net: dict[tuple[Rate, int], int] = {}
    for rate, group in totaled.groups.items():
        for part, sign, default in ((group.sales, 1, 0), (group.returns, -1, -1)):
            for category, gross in part.items():
                if not gross:
                    continue
                key = (rate, ordered[default] if category is None else category)
                net[key] = net.get(key, 0) + sign * gross
    return net


def _deemed_credit(
    rate: Rate,
    group: Group,
    column: RateColumn,
    chosen: tuple[int, ...],
    only: int | None,
    taxes: Mapping[tuple[Rate, int], int],
    rule: RuleSet,
    rounding: RuleSet,
) -> int:
    """only は、その年分に 1 つだけの事業区分。"""
    if group.fully_credited:
        return column.basis
    single = chosen[0] if len(chosen) == 1 else only
    if single is not None:
        ratio = rule.ratio(f"TYPE_{single}")
        return rounding.round(column.basis * ratio.num, ratio.den)
    own = {c: tax for (r, c), tax in taxes.items() if r == rate}
    total = sum(own.values())
    if total == 0:
        # 貸倒れの回収だけがある税率。区分が 2 つ以上あるので、使う率が決まらない
        return 0
    if len(chosen) == 2:
        # 2 つのうち高い方の率をその事業に、低い方の率を残りの全部に使う
        high, low = sorted(chosen, key=lambda c: rule.ratio(f"TYPE_{c}").num, reverse=True)
        part = own.get(high, 0)
        weights = {high: part, low: total - part}
    else:
        weights = own
    # 国税庁の計算の注意に従い、事業区分ごとの税額も 1 円未満を切り捨てる
    ratios = {c: rule.ratio(f"TYPE_{c}") for c in weights}
    deemed = sum(rounding.round(tax * ratios[c].num, ratios[c].den) for c, tax in weights.items())
    return rounding.round(column.basis * deemed, total)


# 2 割特例と 3 割特例


def special_credit(
    group: Group, column: RateColumn, rate: Rate, year: int, rules: Rules, trace: Trace
) -> int:
    rule = rules.find(codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
    row = rule.rows[0]
    ratio = Ratio(1, 1) if group.fully_credited else row.require_ratio()
    return trace.step(
        f"特別控除税額（{label(rate)}） = 基礎となる消費税額 × {percent(ratio)}",
        {"基礎となる消費税額": column.basis},
        rule.round(column.basis * ratio.num, ratio.den),
        rule.reference(row),
        target=f"columns.{label(rate)}.credit",
    )
