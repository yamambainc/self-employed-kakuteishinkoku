"""年分ごとの償却費。手順は docs/design/books/calculation/depreciation.md に書く。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from arithmetic import Ratio, Rounding, RuleReference, Step, multiply
from taxrules import AcquisitionDate, RuleRowMissingError, RuleSet, codes

from books.domain.depreciation.model import (
    DEFERRED_TREATMENTS,
    IMMEDIATE_TREATMENTS,
    Asset,
    AssetClass,
    DepreciationInputError,
    PreviousYear,
    Rules,
    Treatment,
    YearResult,
)
from books.domain.depreciation.periods import business_ratio, count_months, service_period

# 取得日がこの日より前の資産は、旧定額法と旧定率法になる
NEW_METHODS_FROM = date(2007, 4, 1)


@dataclass
class _Amounts:
    """償却の限度に直す前の額と、その基礎。"""

    amount: int
    base: int
    rate: Ratio | None = None
    rate_rule_set_id: str | None = None
    revised_cost: int | None = None
    guarantee: int | None = None
    steps: list[Step] = field(default_factory=list)


def schedule(asset: Asset, through: int, rules: Rules) -> list[YearResult]:
    """最初の年分から through の年分までを、順に計算する。"""
    results: list[YearResult] = []
    previous: YearResult | None = None
    for year in range(asset.first_year, through + 1):
        result = calculate_year(asset, year, previous, rules)
        if result is None:
            break
        results.append(result)
        previous = result
    return results


def calculate_year(
    asset: Asset, year: int, previous: PreviousYear | None, rules: Rules
) -> YearResult | None:
    """1 つの年分を計算する。対象でなければ None。

    previous は、直前の年分の結果。償却を終えて残高が 0 の資産では、最後の年分の結果を渡す。
    取得価額が処理の境界額や限度額に合うかは見ない。資産の登録のときと締めの前に、呼ぶ側が
    available_treatments と special_limit で確かめる。
    """
    _check(asset, rules)
    if year < asset.first_year:
        return None
    period = service_period(asset, year)
    if period is None:
        # 一括償却資産だけは、除却や売却の後も計算を続ける
        if asset.treatment is not Treatment.LUMP_SUM_3Y or year < asset.service_started_on.year:
            return None
        period = (date(year, 1, 1), date(year, 12, 31))
    if previous is not None and previous.closing_book == 0:
        return None
    opening = _opening(asset, year, previous)
    months = count_months(*period)
    found = _depreciate(asset, year, opening, months, previous, rules)
    limit = max(0, opening - _final_book(asset, rules, found))
    depreciation = _step(
        found,
        "償却費 = 計算した額と、残りの限度の少ない方",
        {"計算した額": found.amount, "期首の未償却残高": opening, "限度": limit},
        min(found.amount, limit),
    )
    ratio = _ratio(asset, year, period)
    expense = _step(
        found,
        "必要経費 = 償却費 × 事業で使う割合",
        {"償却費": depreciation, "割合": f"{ratio.num}/{ratio.den}"},
        multiply(depreciation, ratio, Rounding.FLOOR),
        target="expense",
    )
    return YearResult(
        year=year,
        opening_book=opening,
        base=found.base,
        rate=found.rate,
        rate_rule_set_id=found.rate_rule_set_id,
        months=months,
        depreciation=depreciation,
        business_ratio=ratio,
        expense=expense,
        closing_book=opening - depreciation,
        revised_cost=found.revised_cost,
        guarantee=found.guarantee,
        steps=tuple(found.steps),
    )


def _check(asset: Asset, rules: Rules) -> None:
    def fail(code: str, message: str) -> DepreciationInputError:
        return DepreciationInputError(code, message)

    if asset.cost <= 0:
        raise fail("acquisition_amount", "取得価額は正の額にする")
    if asset.acquired_on > asset.service_started_on:
        raise fail("service_started_on", "使い始めた日が、取得日より前になっている")
    if asset.disposal and asset.disposal.on < asset.service_started_on:
        raise fail("disposed_on", "手放した日が、使い始めた日より前になっている")
    if (asset.asset_class is AssetClass.DEFERRED) != (asset.treatment in DEFERRED_TREATMENTS):
        raise fail("treatment", "資産の種類に使えない処理である")
    if (asset.opening_year is None) != (asset.opening_book is None):
        raise fail("opening_book_amount", "期首の年分と未償却残高は、両方を入力する")
    if asset.opening_year is not None and asset.opening_year <= asset.service_started_on.year:
        raise fail("opening_year", "期首の年分は、使い始めた年より後にする")
    if asset.opening_book is not None and not 0 <= asset.opening_book <= asset.cost:
        raise fail("opening_book_amount", "期首の未償却残高が、取得価額の範囲にない")
    if asset.opening_revised_cost is not None:
        if asset.opening_book is None or asset.treatment is not Treatment.DECLINING_BALANCE:
            raise fail(
                "opening_revised_cost_amount", "改定取得価額は、引き継いだ定率法の資産だけに入れる"
            )
        if not asset.opening_book <= asset.opening_revised_cost <= asset.cost:
            raise fail(
                "opening_revised_cost_amount",
                "改定取得価額が、期首の未償却残高から取得価額までの範囲にない",
            )
    if not 0 <= asset.private_use_reduction < asset.cost:
        raise fail("private_use_reduction_amount", "転用までの減価の額が、取得価額の範囲にない")
    if asset.treatment in IMMEDIATE_TREATMENTS and asset.opening_year is not None:
        raise fail("opening_year", "使い始めた年に経費にした資産は、引き継ぐ残高が無い")
    is_regular = asset.treatment in (Treatment.STRAIGHT_LINE, Treatment.DECLINING_BALANCE)
    if asset.private_use_reduction and not is_regular:
        raise fail("treatment", "家事用から転用した資産は、定額法か定率法で償却する")
    if is_regular:
        if asset.acquired_on < NEW_METHODS_FROM:
            raise fail("acquired_on", "2007-03-31 以前に取得した資産の償却には対応していない")
        if asset.useful_life is None:
            raise fail("useful_life_years", "耐用年数が要る")
        methods = rules.find(codes.DEPRECIATION_METHOD, AcquisitionDate(asset.acquired_on))
        try:
            methods.row(asset.asset_class.value, asset.treatment.value)
        except RuleRowMissingError as error:
            raise fail("treatment", "この資産では選べない償却方法である") from error


def _opening(asset: Asset, year: int, previous: PreviousYear | None) -> int:
    if year == asset.first_year:
        if asset.opening_book is not None:
            return asset.opening_book
        return asset.cost - asset.private_use_reduction
    if previous is None or previous.year != year - 1:
        raise DepreciationInputError("previous_year", f"先に {year - 1} 年分を計算する")
    return previous.closing_book


def _ratio(asset: Asset, year: int, period: tuple[date, date]) -> Ratio:
    if asset.disposal and asset.disposal.on.year < year:
        # 手放した後の一括償却資産には、手放した年の割合を使う
        last = service_period(asset, asset.disposal.on.year)
        assert last is not None
        period = last
    return business_ratio(asset.usages, *period)


def _final_book(asset: Asset, rules: Rules, found: _Amounts) -> int:
    if asset.treatment not in (Treatment.STRAIGHT_LINE, Treatment.DECLINING_BALANCE):
        return 0
    rule = rules.find(codes.DEPRECIATION_FINAL_BOOK_AMOUNT, AcquisitionDate(asset.acquired_on))
    row = rule.row("INTANGIBLE" if asset.asset_class is AssetClass.INTANGIBLE else "TANGIBLE")
    return _step(found, "償却の終わりの未償却残高", {}, row.require_amount(), rule.reference(row))


def _step(
    found: _Amounts,
    formula: str,
    inputs: dict[str, int | str],
    result: int,
    *references: RuleReference,
    target: str = "depreciation",
) -> int:
    found.steps.append(Step(formula, inputs, result, references, target))
    return result


def _depreciate(
    asset: Asset,
    year: int,
    opening: int,
    months: int,
    previous: PreviousYear | None,
    rules: Rules,
) -> _Amounts:
    if asset.treatment in IMMEDIATE_TREATMENTS:
        # 使い始めた年に、全額を経費にする
        return _Amounts(amount=opening, base=opening)
    match asset.treatment:
        case Treatment.LUMP_SUM_3Y:
            return _lump_sum(asset, year, opening, rules)
        case Treatment.STRAIGHT_LINE:
            return _straight_line(asset, months, rules)
        case Treatment.DECLINING_BALANCE:
            return _declining_balance(asset, opening, months, previous, rules)
        case Treatment.DEFERRED_EQUAL:
            return _deferred_equal(asset, year, opening, months, rules)
        case _:
            return _deferred_optional(asset, year, opening)


def _lump_sum(asset: Asset, year: int, opening: int, rules: Rules) -> _Amounts:
    rule = rules.find(codes.LUMP_SUM_ASSET_RATIO, AcquisitionDate(asset.acquired_on))
    row = rule.row()
    ratio = row.require_ratio()
    found = _Amounts(amount=0, base=asset.cost, rate=ratio, rate_rule_set_id=rule.id)
    passed = year - asset.service_started_on.year
    # 最後の年は、切り捨てた端数を含む残りの全額とする
    is_last = (passed + 1) * ratio.num >= ratio.den
    found.amount = _step(
        found,
        "一括償却資産の最後の年 = 残りの全額"
        if is_last
        else "一括償却資産の 1 年分 = 取得価額 ÷ 3",
        {"取得価額": asset.cost, "使い始めてからの年数": passed + 1},
        opening if is_last else rule.round(asset.cost * ratio.num, ratio.den),
        rule.reference(row),
    )
    return found


def _life_key(asset: Asset) -> str:
    return str(asset.useful_life)


def _rate(rule: RuleSet, asset: Asset, *keys: str) -> Ratio:
    try:
        return rule.ratio(*keys)
    except RuleRowMissingError as error:
        raise DepreciationInputError(
            "useful_life_years", f"耐用年数 {asset.useful_life} 年の償却率が無い"
        ) from error


def _straight_line(asset: Asset, months: int, rules: Rules) -> _Amounts:
    rule = rules.find(codes.STRAIGHT_LINE_RATE, AcquisitionDate(asset.acquired_on))
    rate = _rate(rule, asset, _life_key(asset))
    found = _Amounts(amount=0, base=asset.cost, rate=rate, rate_rule_set_id=rule.id)
    found.amount = _step(
        found,
        "定額法 = 取得価額 × 償却率 × 月数 ÷ 12",
        {"取得価額": asset.cost, "月数": months},
        rule.round(asset.cost * rate.num * months, rate.den * 12),
        rule.reference(rule.row(_life_key(asset))),
    )
    return found


def _declining_balance(
    asset: Asset, opening: int, months: int, previous: PreviousYear | None, rules: Rules
) -> _Amounts:
    rule = rules.find(codes.DECLINING_BALANCE_RATE, AcquisitionDate(asset.acquired_on))
    life = _life_key(asset)
    rate = _rate(rule, asset, "RATE", life)
    found = _Amounts(amount=0, base=opening, rate=rate, rate_rule_set_id=rule.id)
    revised_cost = previous.revised_cost if previous else asset.opening_revised_cost
    if revised_cost is None and asset.useful_life != 2:
        guarantee_rate = _rate(rule, asset, "GUARANTEE_RATE", life)
        found.guarantee = _step(
            found,
            "償却保証額 = 取得価額 × 保証率",
            {"取得価額": asset.cost},
            # 記録する額だけを丸める。比べるときは、丸めない額を使う
            rule.round(asset.cost * guarantee_rate.num, guarantee_rate.den),
            rule.reference(rule.row("GUARANTEE_RATE", life)),
            target="guarantee",
        )
        before = opening * rate.num * guarantee_rate.den
        if before < asset.cost * guarantee_rate.num * rate.den:
            revised_cost = _starts_revised(asset, opening, previous)
    if revised_cost is not None:
        rate = _rate(rule, asset, "REVISED_RATE", life)
        found.base, found.rate, found.revised_cost = revised_cost, rate, revised_cost
    found.amount = _step(
        found,
        "定率法 = 改定取得価額 × 改定償却率 × 月数 ÷ 12"
        if revised_cost is not None
        else "定率法 = 期首の未償却残高 × 償却率 × 月数 ÷ 12",
        {"基礎になる金額": found.base, "月数": months},
        rule.round(found.base * rate.num * months, rate.den * 12),
        rule.reference(rule.row("RATE" if revised_cost is None else "REVISED_RATE", life)),
    )
    return found


def _starts_revised(asset: Asset, opening: int, previous: PreviousYear | None) -> int:
    """償却保証額を初めて下回った年の、期首の未償却残高。"""
    if previous is None and asset.opening_year is not None:
        # 前の年から下回っていたかどうかは、未償却残高だけでは分からない
        raise DepreciationInputError(
            "opening_revised_cost_amount",
            "引き継いだ資産の、改定取得価額が要る。"
            "この年分から改定償却率を使うなら、期首の未償却残高を入れる",
        )
    return opening


def _deferred_equal(asset: Asset, year: int, opening: int, months: int, rules: Rules) -> _Amounts:
    rule = rules.find(codes.DEFERRED_ASSET_MONTHS, AcquisitionDate(asset.acquired_on))
    row = rule.row()
    total = row.require_amount()
    passed = (
        count_months(asset.service_started_on, date(year - 1, 12, 31))
        if year > asset.service_started_on.year
        else 0
    )
    if asset.disposal and asset.disposal.on.year == year and passed + months < total:
        return _deferred_closing_year(asset, year, opening)
    is_last = passed + months >= total
    found = _Amounts(amount=0, base=asset.cost)
    found.amount = _step(
        found,
        "開業費の最後の年 = 残りの全額" if is_last else "開業費の均等償却 = 開業費 ÷ 60 × 月数",
        {"開業費": asset.cost, "月数": months, "前の年までの月数": passed},
        opening if is_last else rule.round(asset.cost * months, total),
        rule.reference(row),
    )
    return found


def _deferred_closing_year(asset: Asset, year: int, opening: int) -> _Amounts:
    """廃業した年。後の年には償却できないので、額の入力が無ければ、残りの全額とする。"""
    chosen = asset.optional_amounts.get(year)
    if chosen is not None:
        return _deferred_optional(asset, year, opening)
    found = _Amounts(amount=opening, base=asset.cost)
    _step(
        found,
        "廃業した年の開業費 = 残りの全額（確定申告書に記載して償却する額）",
        {"未償却残高": opening},
        opening,
    )
    return found


def _deferred_optional(asset: Asset, year: int, opening: int) -> _Amounts:
    amount = asset.optional_amounts.get(year, 0)
    if not 0 <= amount <= opening:
        raise DepreciationInputError("optional_amount", "償却の額が、未償却残高の範囲にない")
    found = _Amounts(amount=amount, base=asset.cost)
    _step(found, "開業費の任意償却 = 利用者が決めた額", {"未償却残高": opening}, amount)
    return found
