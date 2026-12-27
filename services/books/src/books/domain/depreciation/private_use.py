"""家事用から事業用に転用した資産の、転用日までの減価の額。"""

from __future__ import annotations

from datetime import date

from arithmetic import Step
from taxrules import AcquisitionDate, RuleRowMissingError, codes

from books.domain.depreciation.model import AssetClass, DepreciationInputError, Rules
from books.domain.depreciation.periods import full_months


def private_use_reduction(
    asset_class: AssetClass,
    cost: int,
    useful_life: int,
    acquired_on: date,
    converted_on: date,
    rules: Rules,
) -> Step:
    """減価の額と、その根拠。旧定額法に準じて計算する。"""
    if asset_class in (AssetClass.INTANGIBLE, AssetClass.DEFERRED):
        raise DepreciationInputError("asset_class", "形の無い資産の転用には対応していない")
    if converted_on < acquired_on:
        raise DepreciationInputError("service_started_on", "使い始めた日が、取得日より前である")
    on = AcquisitionDate(acquired_on)
    rule = rules.find(codes.PRIVATE_USE_REDUCTION, on)
    life = rule.ratio("LIFE")
    years, rest = divmod(full_months(acquired_on, converted_on), 12)
    years += rest >= 6
    longer_life = useful_life * life.num // life.den
    rates = rules.find(codes.OLD_STRAIGHT_LINE_RATE, on)
    try:
        rate_row = rates.row(str(longer_life))
    except RuleRowMissingError as error:
        raise DepreciationInputError(
            "useful_life_years",
            f"耐用年数の 1.5 倍（{longer_life} 年）の、旧定額法の償却率が無い",
        ) from error
    rate, base = rate_row.require_ratio(), rule.ratio("COST")
    limit = rule.ratio("LIMIT")
    amount = min(
        rule.round(cost * base.num * rate.num * years, base.den * rate.den),
        rule.round(cost * limit.num, limit.den),
    )
    return Step(
        "減価の額 = 取得価額 × 0.9 × 旧定額法の償却率 × 年数（取得価額の 95% まで）",
        {"取得価額": cost, "耐用年数の 1.5 倍": longer_life, "家事に使った年数": years},
        amount,
        (rule.reference(rule.row("COST")), rates.reference(rate_row)),
        "private_use_reduction",
    )
