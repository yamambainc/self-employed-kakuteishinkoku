"""減価償却。期待値の出典を、それぞれの隣に書く。"""

from dataclasses import replace
from datetime import date
from itertools import pairwise
from typing import Any

import pytest
from arithmetic import Ratio
from books.domain.depreciation import (
    Asset,
    AssetClass,
    DepreciationInputError,
    Disposal,
    PreviousResult,
    Treatment,
    Usage,
    YearResult,
    available_treatments,
    calculate_year,
    judgement_amount,
    private_use_reduction,
    retirement_loss,
    schedule,
    special_limit,
    special_total,
)
from books.domain.depreciation.periods import count_months, full_months
from hypothesis import given
from hypothesis import strategies as st
from taxrules import RuleBook, RuleMissingError, read_rules

BOOK = RuleBook(read_rules())
A, T = AssetClass, Treatment
ALWAYS = date(2000, 1, 1)
FULL = (Usage(Ratio(1, 1), ALWAYS),)


def asset(
    cost: int = 1_000_000,
    treatment: Treatment = T.STRAIGHT_LINE,
    started: date = date(2026, 1, 1),
    life: int | None = 10,
    **changes: Any,
) -> Asset:
    made = Asset(
        asset_class=A.TOOLS,
        treatment=treatment,
        acquired_on=started,
        service_started_on=started,
        cost=cost,
        usages=FULL,
        useful_life=life,
    )
    return replace(made, **changes)


def amounts(item: Asset, through: int = 2100) -> list[int]:
    return [r.depreciation for r in schedule(item, through, BOOK) if r.depreciation]


# 国税庁 No.2106 の具体例（取得価額 100 万円、耐用年数 10 年）
# https://www.nta.go.jp/taxes/shiraberu/taxanswer/shotoku/2106.htm


def test_guide_straight_line() -> None:
    assert amounts(asset()) == [100_000] * 9 + [99_999]


def test_guide_declining_balance() -> None:
    results = schedule(asset(treatment=T.DECLINING_BALANCE), 2035, BOOK)
    assert [r.depreciation for r in results] == [
        200_000,
        160_000,
        128_000,
        102_400,
        81_920,
        65_536,
        65_536,
        65_536,
        65_536,
        65_535,
    ]
    assert results[0].guarantee == 65_520
    seventh = results[6]
    assert (seventh.opening_book, seventh.revised_cost) == (262_144, 262_144)
    assert (seventh.base, seventh.rate) == (262_144, Ratio(250, 1000))
    assert results[5].revised_cost is None
    assert results[-1].closing_book == 1


def test_mock_desk() -> None:
    """画面の見本：作業机 150,000 円、15 年、7 月から、事業で 80%。"""
    item = asset(
        150_000, started=date(2026, 7, 1), life=15, usages=(Usage(Ratio(80, 100), ALWAYS),)
    )
    result = calculate_year(item, 2026, None, BOOK)
    assert result is not None
    assert (result.months, result.depreciation, result.expense) == (6, 5_025, 4_020)
    assert (result.private_amount, result.closing_book) == (1_005, 144_975)
    assert result.steps[0].rules[0].code == "straight_line_rate"
    assert result.steps[0].rules[0].values["rate"] == "67/1000"


def test_fraction_is_rounded_up_once() -> None:
    # 100,001 × 0.334 × 7 ÷ 12 = 19,483.5...
    result = calculate_year(asset(100_001, started=date(2026, 6, 15), life=3), 2026, None, BOOK)
    assert result is not None
    assert (result.months, result.depreciation) == (7, 19_484)


# 月数


@pytest.mark.parametrize(
    ("start", "end", "months"),
    [
        (date(2026, 6, 15), date(2026, 12, 31), 7),
        (date(2026, 1, 1), date(2026, 1, 1), 1),
        (date(2026, 1, 1), date(2026, 7, 1), 7),
        (date(2026, 12, 31), date(2026, 12, 31), 1),
        (date(2025, 11, 1), date(2026, 2, 28), 4),
    ],
)
def test_count_months(start: date, end: date, months: int) -> None:
    assert count_months(start, end) == months


def test_disposal_year() -> None:
    item = asset(disposal=Disposal(date(2028, 7, 1)))
    results = schedule(item, 2035, BOOK)
    assert [r.year for r in results] == [2026, 2027, 2028]
    # 1,000,000 × 0.1 × 7 ÷ 12 = 58,333.3
    assert (results[-1].months, results[-1].depreciation) == (7, 58_334)
    assert results[-1].closing_book == 800_000 - 58_334


# 一括償却と、使い始めた年に経費にする資産


@pytest.mark.parametrize(
    ("cost", "expected"),
    [
        (150_000, [50_000] * 3),
        (100_000, [33_333, 33_333, 33_334]),
        (199_999, [66_666, 66_666, 66_667]),
    ],
)
def test_lump_sum(cost: int, expected: list[int]) -> None:
    item = asset(cost, T.LUMP_SUM_3Y, date(2026, 12, 31), None)
    assert amounts(item) == expected
    # 手放しても、3 年目まで続ける。割合は、手放した年のものを使う
    usages = (
        Usage(Ratio(1, 2), ALWAYS, date(2026, 12, 31)),
        Usage(Ratio(1, 1), date(2027, 1, 1)),
    )
    sold = replace(item, disposal=Disposal(date(2026, 12, 31)), usages=usages)
    results = schedule(sold, 2035, BOOK)
    assert [r.depreciation for r in results] == expected
    assert {r.business_ratio for r in results} == {Ratio(1, 2)}


@pytest.mark.parametrize("treatment", [T.EXPENSE, T.SMALL_ASSET_SPECIAL])
def test_immediate_expense(treatment: Treatment) -> None:
    results = schedule(asset(280_000, treatment, date(2026, 4, 15), None), 2030, BOOK)
    assert [(r.year, r.depreciation, r.closing_book) for r in results] == [(2026, 280_000, 0)]


def test_lump_sum_carried_from_previous_books() -> None:
    item = asset(
        100_000, T.LUMP_SUM_3Y, date(2025, 3, 1), None, opening_year=2026, opening_book=66_667
    )
    assert amounts(item) == [33_333, 33_334]


# 開業費


def startup(treatment: Treatment, **changes: Any) -> Asset:
    return asset(100_000, treatment, date(2026, 4, 1), None, asset_class=A.DEFERRED, **changes)


def test_startup_costs_in_equal_amounts() -> None:
    # 100,000 ÷ 60 × 9 = 15,000、× 12 = 20,000。60 か月目は 2031 年 3 月
    assert amounts(startup(T.DEFERRED_EQUAL)) == [15_000, 20_000, 20_000, 20_000, 20_000, 5_000]
    odd = amounts(replace(startup(T.DEFERRED_EQUAL), cost=100_003))
    assert odd[:2] == [15_000, 20_000]
    assert sum(odd) == 100_003


def test_startup_costs_when_the_business_closes() -> None:
    """廃業した年に残りの全額を償却する。所得税法施行令 第 137 条第 3 項。"""
    item = asset(
        600_000,
        T.DEFERRED_EQUAL,
        date(2024, 4, 1),
        None,
        asset_class=A.DEFERRED,
        disposal=Disposal(date(2025, 6, 30)),
    )
    assert amounts(item) == [90_000, 510_000]
    assert amounts(replace(item, optional_amounts={2025: 60_000})) == [90_000, 60_000]
    with pytest.raises(DepreciationInputError, match="未償却残高"):
        amounts(replace(item, optional_amounts={2025: 510_001}))


def test_startup_costs_with_chosen_amounts() -> None:
    item = startup(T.DEFERRED_OPTIONAL, optional_amounts={2027: 30_000, 2030: 70_000})
    results = schedule(item, 2035, BOOK)
    assert [r.depreciation for r in results] == [0, 30_000, 0, 0, 70_000]
    too_much = replace(item, optional_amounts={2026: 100_001})
    with pytest.raises(DepreciationInputError, match="未償却残高"):
        schedule(too_much, 2026, BOOK)


# 家事用からの転用


@pytest.mark.parametrize(
    ("converted", "years"),
    [
        (date(2026, 7, 31), 2),  # 2 年と 5 か月あまり
        (date(2026, 8, 1), 3),  # 2 年と 6 か月
        (date(2024, 7, 31), 0),
    ],
)
def test_private_use_reduction(converted: date, years: int) -> None:
    """4 年の 1.5 倍は 6 年で、旧定額法の償却率は 0.166。"""
    step = private_use_reduction(A.TOOLS, 200_000, 4, date(2024, 2, 1), converted, BOOK)
    assert step.result == 29_880 * years
    assert step.inputs["耐用年数の 1.5 倍"] == 6


def test_private_use_reduction_has_limit() -> None:
    step = private_use_reduction(A.TOOLS, 200_000, 4, date(2010, 1, 1), date(2026, 1, 1), BOOK)
    assert step.result == 190_000


def test_converted_asset_keeps_its_acquisition_cost_as_base() -> None:
    item = asset(200_000, started=date(2026, 8, 1), life=4, private_use_reduction=89_640)
    item = replace(item, acquired_on=date(2024, 2, 1))
    results = schedule(item, 2035, BOOK)
    assert results[0].opening_book == 110_360
    # 200,000 × 0.25 × 5 ÷ 12 = 20,833.3
    assert [r.depreciation for r in results[:4]] == [20_834, 50_000, 39_525, 0]
    assert results[2].closing_book == 1


# 事業で使う割合


def test_ratio_is_weighted_by_months() -> None:
    usages = (
        Usage(Ratio(1, 1), ALWAYS, date(2026, 4, 14)),
        Usage(Ratio(1, 2), date(2026, 4, 15)),
    )
    result = calculate_year(asset(1_200_000, usages=usages), 2026, None, BOOK)
    assert result is not None
    # 4 月までの 4 か月は 100%、残りの 8 か月は 50%
    assert result.business_ratio.num * 3 == result.business_ratio.den * 2
    assert (result.depreciation, result.expense) == (120_000, 80_000)


def test_missing_ratio_is_rejected() -> None:
    usages = (Usage(Ratio(1, 1), ALWAYS, date(2026, 6, 30)),)
    with pytest.raises(DepreciationInputError, match="割合"):
        calculate_year(asset(usages=usages), 2026, None, BOOK)


def test_retirement_loss() -> None:
    assert retirement_loss(100_001, 0, Ratio(1, 2)) == retirement_loss(110_001, 10_000, Ratio(1, 2))
    found = retirement_loss(100_001, 0, Ratio(1, 2))
    assert (found.expense, found.private_amount) == (50_000, 50_001)
    assert retirement_loss(100, 200, Ratio(1, 1)).expense == 0


# 帳簿の開始より前から持つ資産


def figures(results: list[YearResult]) -> list[tuple[int | None, ...]]:
    return [
        (r.year, r.opening_book, r.base, r.depreciation, r.closing_book, r.revised_cost)
        for r in results
    ]


def test_carried_asset_continues_the_same_schedule() -> None:
    for treatment in (T.STRAIGHT_LINE, T.DECLINING_BALANCE):
        whole = schedule(asset(treatment=treatment, started=date(2020, 5, 1)), 2035, BOOK)
        for i in range(1, len(whole)):
            carried = asset(
                treatment=treatment,
                started=date(2020, 5, 1),
                opening_year=whole[i].year,
                opening_book=whole[i].opening_book,
                opening_revised_cost=whole[i].revised_cost,
            )
            assert figures(schedule(carried, 2035, BOOK)) == figures(whole[i:])


def test_revised_cost_is_required_when_already_switched() -> None:
    item = asset(
        treatment=T.DECLINING_BALANCE,
        started=date(2018, 1, 1),
        opening_year=2026,
        opening_book=131_072,
    )
    with pytest.raises(DepreciationInputError) as caught:
        calculate_year(item, 2026, None, BOOK)
    assert caught.value.code == "opening_revised_cost_amount"
    result = calculate_year(replace(item, opening_revised_cost=262_144), 2026, None, BOOK)
    assert result is not None
    assert result.depreciation == 65_536


# 選べる処理


@pytest.mark.parametrize(
    ("day", "amount", "is_blue", "small"),
    [
        (date(2026, 3, 31), 99_999, True, [T.EXPENSE]),
        (date(2026, 3, 31), 100_000, True, [T.LUMP_SUM_3Y, T.SMALL_ASSET_SPECIAL]),
        (date(2026, 3, 31), 199_999, False, [T.LUMP_SUM_3Y]),
        (date(2026, 3, 31), 200_000, True, [T.SMALL_ASSET_SPECIAL]),
        (date(2026, 3, 31), 299_999, True, [T.SMALL_ASSET_SPECIAL]),
        (date(2026, 3, 31), 300_000, True, []),
        (date(2026, 4, 1), 300_000, True, [T.SMALL_ASSET_SPECIAL]),
        (date(2026, 4, 1), 399_999, True, [T.SMALL_ASSET_SPECIAL]),
        (date(2026, 4, 1), 400_000, True, []),
        (date(2029, 3, 31), 399_999, True, [T.SMALL_ASSET_SPECIAL]),
        (date(2029, 4, 1), 399_999, True, []),
    ],
)
def test_small_asset_boundaries(
    day: date, amount: int, is_blue: bool, small: list[Treatment]
) -> None:
    found = available_treatments(A.TOOLS, day, amount, BOOK, is_blue=is_blue)
    methods = [] if small == [T.EXPENSE] else [T.STRAIGHT_LINE, T.DECLINING_BALANCE]
    assert found == methods + small


def test_treatments_by_class() -> None:
    def found(kind: AssetClass, day: date, **flags: bool) -> list[Treatment]:
        return available_treatments(kind, day, 500_000, BOOK, is_blue=True, **flags)

    assert found(A.BUILDING_FIXTURES, date(2016, 3, 31)) == [T.STRAIGHT_LINE, T.DECLINING_BALANCE]
    assert found(A.BUILDING_FIXTURES, date(2016, 4, 1)) == [T.STRAIGHT_LINE]
    assert found(A.INTANGIBLE, date(2026, 1, 1)) == [T.STRAIGHT_LINE]
    assert found(A.TOOLS, date(2007, 3, 31)) == []
    assert found(A.DEFERRED, date(2026, 1, 1)) == [T.DEFERRED_OPTIONAL, T.DEFERRED_EQUAL]
    assert found(A.TOOLS, date(2026, 1, 1), is_short_lived=True) == [T.EXPENSE]
    rental = available_treatments(
        A.TOOLS, date(2026, 1, 1), 50_000, BOOK, is_blue=True, is_rental=True
    )
    assert rental == [T.STRAIGHT_LINE, T.DECLINING_BALANCE]


def test_judgement_amount_follows_accounting() -> None:
    assert judgement_amount(330_000, 30_000, tax_excluded=False) == 330_000
    assert judgement_amount(330_000, 30_000, tax_excluded=True) == 300_000
    # 経過措置で 70% だけを仮払消費税にしたときは、残りが取得価額に入る
    assert judgement_amount(330_000, 21_000, tax_excluded=True) == 309_000


@pytest.mark.parametrize(
    ("year", "opened", "closed", "limit"),
    [
        (2026, None, None, 3_000_000),
        (2026, date(2026, 4, 15), None, 2_250_000),
        (2026, None, date(2026, 3, 1), 750_000),
        (2026, date(2026, 3, 31), date(2026, 5, 1), 750_000),
        (2026, date(2025, 4, 1), None, 3_000_000),
        (2026, None, date(2025, 12, 31), 0),
        (2029, None, None, 3_000_000),
        (2030, None, None, 0),
    ],
)
def test_special_limit(year: int, opened: date | None, closed: date | None, limit: int) -> None:
    assert special_limit(year, BOOK, opened_on=opened, closed_on=closed) == limit


def test_special_total_counts_by_first_year_of_use() -> None:
    items = [
        asset(300_000, T.SMALL_ASSET_SPECIAL, date(2026, 12, 31), None),
        asset(
            200_000, T.SMALL_ASSET_SPECIAL, date(2027, 1, 1), None, acquired_on=date(2026, 12, 1)
        ),
        asset(100_000, T.LUMP_SUM_3Y, date(2026, 5, 1), None),
    ]
    assert (special_total(items, 2026), special_total(items, 2027)) == (300_000, 200_000)


# 誤った入力


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"cost": 0}, "acquisition_amount"),
        ({"acquired_on": date(2026, 1, 2)}, "service_started_on"),
        ({"disposal": Disposal(date(2025, 12, 31))}, "disposed_on"),
        ({"asset_class": A.DEFERRED}, "treatment"),
        ({"treatment": T.DEFERRED_EQUAL}, "treatment"),
        ({"opening_year": 2027}, "opening_book_amount"),
        ({"opening_year": 2026, "opening_book": 1}, "opening_year"),
        ({"opening_year": 2027, "opening_book": 1_000_001}, "opening_book_amount"),
        ({"acquired_on": date(2007, 3, 31)}, "acquired_on"),
        ({"useful_life": None}, "useful_life_years"),
        ({"useful_life": 51}, "useful_life_years"),
        ({"asset_class": A.BUILDING, "treatment": T.DECLINING_BALANCE}, "treatment"),
        ({"treatment": T.LUMP_SUM_3Y, "private_use_reduction": 1}, "treatment"),
        ({"treatment": T.EXPENSE, "opening_year": 2027, "opening_book": 1}, "opening_year"),
    ],
)
def test_invalid_input(changes: dict[str, Any], code: str) -> None:
    item = replace(asset(), **changes)
    with pytest.raises(DepreciationInputError) as caught:
        calculate_year(item, item.first_year, None, BOOK)
    assert caught.value.code == code


@pytest.mark.parametrize("life", [1, 70])
def test_private_use_reduction_without_a_rate(life: int) -> None:
    with pytest.raises(DepreciationInputError) as caught:
        private_use_reduction(A.TOOLS, 200_000, life, date(2024, 2, 1), date(2026, 8, 1), BOOK)
    assert caught.value.code == "useful_life_years"


@pytest.mark.parametrize(
    ("treatment", "revised"),
    [
        (T.STRAIGHT_LINE, 500_000),
        (T.DECLINING_BALANCE, 499_999),
        (T.DECLINING_BALANCE, 1_000_001),
    ],
)
def test_opening_revised_cost_is_checked(treatment: Treatment, revised: int) -> None:
    item = asset(
        treatment=treatment,
        started=date(2020, 1, 1),
        opening_year=2026,
        opening_book=500_000,
        opening_revised_cost=revised,
    )
    with pytest.raises(DepreciationInputError) as caught:
        calculate_year(item, 2026, None, BOOK)
    assert caught.value.code == "opening_revised_cost_amount"


def test_saved_values_are_enough_for_the_next_year() -> None:
    item = asset(treatment=T.DECLINING_BALANCE)
    results = schedule(item, 2036, BOOK)
    for before, after in pairwise(results):
        saved = PreviousResult(before.year, before.closing_book, before.revised_cost)
        assert calculate_year(item, after.year, saved, BOOK) == after


def test_result_keeps_the_rule_set_of_the_rate() -> None:
    class Saved:
        """データベースから引いたときと同じく、id を持つ。"""

        def find(self, code: Any, on: Any) -> Any:
            return replace(BOOK.find(code, on), id=code.code)

        find_optional = find

    for treatment, code in (
        (T.STRAIGHT_LINE, "straight_line_rate"),
        (T.DECLINING_BALANCE, "declining_balance_rate"),
        (T.LUMP_SUM_3Y, "lump_sum_asset_ratio"),
        (T.EXPENSE, None),
    ):
        result = calculate_year(asset(100_000, treatment), 2026, None, Saved())
        assert result is not None
        assert result.rate_rule_set_id == code


def test_steps_name_the_result_they_explain() -> None:
    result = schedule(asset(treatment=T.DECLINING_BALANCE), 2026, BOOK)[0]
    last = {step.target: step.result for step in result.steps}
    assert last == {
        "guarantee": result.guarantee,
        "depreciation": result.depreciation,
        "expense": result.expense,
    }


def test_years_must_be_calculated_in_order() -> None:
    first = calculate_year(asset(), 2026, None, BOOK)
    for previous in (None, first):
        with pytest.raises(DepreciationInputError, match="先に 2027"):
            calculate_year(asset(), 2028, previous, BOOK)
    assert calculate_year(asset(), 2025, None, BOOK) is None


def test_old_declining_balance_rate_is_missing() -> None:
    """2012-03-31 以前の定率法は、償却率が違う。値が無いので計算を止める。"""
    item = asset(treatment=T.DECLINING_BALANCE, started=date(2012, 3, 31))
    with pytest.raises(RuleMissingError):
        calculate_year(item, 2012, None, BOOK)


# いつも成り立つ性質


@st.composite
def regular_assets(draw: st.DrawFn) -> Asset:
    kind = draw(st.sampled_from([A.TOOLS, A.INTANGIBLE]))
    methods = [T.STRAIGHT_LINE] if kind is A.INTANGIBLE else [T.STRAIGHT_LINE, T.DECLINING_BALANCE]
    return asset(
        draw(st.integers(100_000, 50_000_000)),
        draw(st.sampled_from(methods)),
        draw(st.dates(date(2012, 4, 1), date(2030, 12, 31))),
        draw(st.integers(2, 50)),
        asset_class=kind,
        usages=(Usage(Ratio(draw(st.integers(0, 100)), 100), ALWAYS),),
    )


@given(regular_assets())
def test_whole_life_adds_up_to_the_cost(item: Asset) -> None:
    results = schedule(item, item.first_year + 60, BOOK)
    final = 0 if item.asset_class is A.INTANGIBLE else 1
    assert sum(r.depreciation for r in results) == item.cost - final
    assert results[-1].closing_book == final
    assert item.useful_life is not None
    # 月割の分だけ、耐用年数の翌年までかかる
    assert len([r for r in results if r.depreciation]) <= item.useful_life + 1
    for before, after in pairwise(results):
        assert after.opening_book == before.closing_book
    for r in results:
        assert 0 <= r.expense <= r.depreciation
        assert r.expense + r.private_amount == r.depreciation


@given(st.integers(1, 10**7), st.sampled_from([T.LUMP_SUM_3Y, T.DEFERRED_EQUAL]))
def test_equal_methods_leave_nothing(cost: int, treatment: Treatment) -> None:
    kind = A.DEFERRED if treatment is T.DEFERRED_EQUAL else A.TOOLS
    item = asset(cost, treatment, date(2026, 4, 1), None, asset_class=kind)
    results = schedule(item, 2040, BOOK)
    assert sum(r.depreciation for r in results) == cost
    assert results[-1].closing_book == 0


@given(st.dates(date(2020, 1, 1), date(2030, 1, 1)), st.integers(0, 4000))
def test_full_months_never_exceeds_counted_months(start: date, days: int) -> None:
    end = date.fromordinal(start.toordinal() + days)
    assert 0 <= full_months(start, end) <= count_months(start, end)
