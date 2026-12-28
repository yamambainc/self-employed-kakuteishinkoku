"""消費税。期待値の出典を、それぞれの隣に書く。"""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from books.domain.consumption_tax import (
    Answer,
    ConsumptionTaxInputError,
    InventoryAdjustment,
    LiabilityInput,
    LiabilityReason,
    Method,
    Period,
    Rate,
    SimplifiedDetail,
    StandardDetail,
    Stopped,
    StopReason,
    TaxInput,
    TaxLine,
    TaxResult,
    calculate,
    can_use_simplified,
    can_use_special,
    compare,
    judge_liability,
    settlement_entry,
    special_code,
    split_line,
    taxable_sales,
)
from books.usecase.consumption_tax_result import to_contract
from closing_contract import simplified_tax_notices
from closing_contract.model import ConsumptionTaxResult
from consumption_tax_examples import (
    BOOK,
    FOOD,
    GENERAL,
    REDUCED,
    SIMPLIFIED,
    SPECIAL,
    STANDARD,
    data,
    line,
    purchase,
    run,
    sale,
)
from hypothesis import given
from hypothesis import strategies as st


def stops(source: TaxInput) -> tuple[StopReason, ...]:
    result = calculate(source, BOOK)
    assert isinstance(result, Stopped)
    return result.reasons


# 国税庁の記載例。申告書と付表の全部の欄は、filing の test_consumption_tax_sheets.py で確かめる


def test_general_example() -> None:
    totals = run(GENERAL).totals
    assert (totals.base, totals.tax, totals.credit) == (20_819_000, 1_434_529, 1_278_788)
    assert (totals.national, totals.local, totals.balance) == (155_700, 43_900, 199_600)


def test_simplified_example() -> None:
    totals, detail = run(SIMPLIFIED).totals, detail_of(SIMPLIFIED)
    assert (totals.base, totals.tax, totals.credit) == (16_717_000, 1_156_022, 924_817)
    assert (totals.national, totals.local, totals.balance) == (231_200, 65_200, 296_400)
    assert {f.categories: f.total for f in detail.formulas} == {(): 920_845, (2,): 924_817}


@pytest.mark.parametrize("method", list(Method))
def test_special_example(method: Method) -> None:
    totals = run(replace(SPECIAL, method=method)).totals
    assert (totals.base, totals.tax) == (6_008_000, 468_624)
    assert (totals.credit, totals.returns) == (363_956, 13_678)
    assert (totals.national, totals.local, totals.balance) == (90_900, 25_600, 116_500)


def test_values_of_the_sample_return_file() -> None:
    """申告データの見本と同じ数字。"""
    result = run(data(sale(4_800_000), uses_special=True))
    column = result.columns[STANDARD]
    assert (column.consideration, column.base, column.tax) == (4_363_636, 4_363_000, 340_314)
    assert column.credit == 272_251
    assert (result.totals.national, result.totals.local) == (68_000, 19_100)
    assert result.totals.balance == 87_100


# 納税義務


def liability(**changes: Any) -> LiabilityInput:
    values: dict[str, Any] = {
        "year": 2026,
        "is_registered": False,
        "has_elected": False,
        "base_period_sales": 10_000_000,
        "specified_period_sales": 10_000_000,
    }
    return LiabilityInput(**(values | changes))


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, False),
        ({"base_period_sales": 10_000_001}, True),
        ({"specified_period_sales": 10_000_001}, True),
        # 給与等の支払額で判定してもよい
        ({"specified_period_sales": 10_000_001, "specified_period_salary": 10_000_000}, False),
        ({"specified_period_sales": 10_000_001, "specified_period_salary": 10_000_001}, True),
        ({"specified_period_sales": None, "specified_period_salary": 0}, False),
        ({"specified_period_sales": None}, None),
        ({"base_period_sales": None}, None),
        ({"base_period_sales": None, "is_registered": True}, True),
        ({"has_elected": True}, True),
        ({"is_restricted": True}, True),
    ],
)
def test_liability(changes: dict[str, Any], expected: bool | None) -> None:
    assert judge_liability(liability(**changes), BOOK).is_taxable is expected


def test_liability_reports_every_reason() -> None:
    found = judge_liability(liability(is_registered=True, base_period_sales=10_000_001), BOOK)
    assert found.reasons == (LiabilityReason.REGISTERED, LiabilityReason.BASE_PERIOD_SALES)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, True),
        ({"is_registered": False}, False),
        ({"base_period_sales": 10_000_001}, False),
        ({"specified_period_sales": 10_000_001}, False),
        ({"is_restricted": True}, False),
        ({"base_period_sales": None}, None),
        ({"base_period_sales": None, "specified_period_sales": 10_000_001}, False),
        ({"year": 2028}, True),
        ({"year": 2029}, False),
    ],
)
def test_who_can_use_the_special(changes: dict[str, Any], expected: bool | None) -> None:
    found = can_use_special(liability(**({"is_registered": True} | changes)), BOOK)
    assert found is expected


def test_who_can_use_the_simplified_method() -> None:
    def judge(sales: int | None, *, has_notice: bool = True) -> bool | None:
        return can_use_simplified(2026, sales, BOOK, has_notice=has_notice)

    assert judge(50_000_000) is True
    assert judge(50_000_001) is False
    assert judge(None) is None
    assert judge(None, has_notice=False) is False


@pytest.mark.parametrize(
    ("year", "code", "credit"),
    [
        (2026, "TWENTY_PERCENT", 624_000),
        (2027, "THIRTY_PERCENT", 546_000),
        (2028, "THIRTY_PERCENT", 546_000),
    ],
)
def test_special_ratio_by_year(year: int, code: str, credit: int) -> None:
    assert special_code(year, BOOK) == code
    source = data(sale(11_000_000, date(year, 5, 1)), year=year, uses_special=True)
    assert run(source).totals.credit == credit


def test_special_is_refused_after_it_ends() -> None:
    assert special_code(2029, BOOK) is None
    source = data(sale(1_100_000, date(2029, 5, 1)), year=2029, uses_special=True)
    with pytest.raises(ConsumptionTaxInputError):
        calculate(source, BOOK)


def test_taxable_sales_of_a_year_with_a_switch() -> None:
    """免税の期間は税込のまま、課税の期間は税抜。返品を引き、免税売上を足す。"""
    year = Period(date(2026, 1, 1), date(2026, 12, 31))
    lines = [
        sale(1_100_000, date(2026, 3, 31)),
        sale(1_100_000, date(2026, 4, 1)),
        line(110_000, date(2026, 6, 1), "SALE_RETURN"),
        sale(50_000, treatment="EXPORT", rate_kind=None),
        sale(70_000, treatment="EXEMPT", rate_kind=None),
        sale(999, date(2027, 1, 1)),
        purchase(500_000),
    ]
    taxable = (Period(date(2026, 4, 1), date(2026, 12, 31)),)
    assert taxable_sales(lines, year, taxable, BOOK) == 1_100_000 + 900_000 + 50_000


# 対象の行


def test_lines_outside_the_taxable_period_are_ignored() -> None:
    inside = sale(1_100_000, date(2026, 4, 1))
    source = data(
        inside,
        sale(1_100_000, date(2026, 3, 31)),
        # 登録の前に引き渡した売上を、後の日で計上した行
        sale(1_100_000, date(2026, 4, 1), tax_date=date(2026, 3, 31)),
        purchase(550_000, date(2026, 3, 31)),
        sale(1_100_000, date(2027, 1, 1)),
        sale(1_100_000, date(2026, 5, 1), treatment="OUT_OF_SCOPE"),
        taxable_from=date(2026, 4, 1),
    )
    assert run(source).totals == run(replace(source, lines=(inside,))).totals


@pytest.mark.parametrize("side", ["SALE_RETURN", "BAD_DEBT"])
def test_original_sale_must_have_been_taxable(side: str) -> None:
    base = sale(11_000_000)
    past = line(110_000, date(2026, 5, 1), side, tax_date=date(2025, 6, 1))
    exempt = data(base, past)
    taxable = replace(exempt, past_taxable_periods=(Period(date(2025, 6, 1), date(2025, 12, 31)),))
    assert run(exempt).totals.deduction == 0
    assert run(taxable).totals.deduction == 7_800


def test_recovery_of_a_bad_debt() -> None:
    def excess(*, was_credited: bool) -> int:
        recovered = line(110_000, side="BAD_DEBT_RECOVERY", was_credited=was_credited)
        return run(data(sale(11_000_000), recovered)).totals.excess

    assert excess(was_credited=True) == 7_800
    assert excess(was_credited=False) == 0


def test_reversal_cancels_the_line() -> None:
    once = data(sale(1_100_000), purchase(330_000))
    twice = replace(once, lines=(*once.lines, sale(220_000), sale(-220_000)))
    assert run(once).totals == run(twice).totals


# 本則課税


@pytest.mark.parametrize(
    ("on", "credit"),
    [
        (date(2026, 9, 30), 62_400),
        (date(2026, 10, 1), 54_600),
        (date(2028, 9, 30), 54_600),
        (date(2028, 10, 1), 39_000),
        (date(2030, 9, 30), 39_000),
        (date(2030, 10, 1), 23_400),
        (date(2031, 9, 30), 23_400),
        (date(2031, 10, 1), 0),
    ],
)
def test_transitional_credit(on: date, credit: int) -> None:
    """税込 1,100,000 円の税額 78,000 円に、仕入の日の割合を掛ける。"""
    source = data(
        sale(11_000_000, on), purchase(1_100_000, on, invoice_status="TRANSITIONAL"), year=on.year
    )
    assert run(source).totals.credit == credit


def test_purchase_without_an_invoice_is_not_credited() -> None:
    source = data(
        sale(11_000_000),
        purchase(1_100_000, invoice_status="NONE"),
        purchase(110_000, invoice_status="LEDGER_ONLY"),
    )
    assert run(source).totals.credit == 7_800


def test_inventory_adjustment() -> None:
    def credit(cost: int, **changes: Any) -> int:
        item = InventoryAdjustment(cost, "STANDARD", date(2026, 9, 30), **changes)
        source = data(sale(11_000_000), purchase(1_100_000), inventory=(item,))
        return run(source).totals.credit

    assert credit(110_000) == 78_000 + 7_800
    assert credit(-110_000) == 78_000 - 7_800
    assert credit(110_000, is_transitional=True) == 78_000 + 6_240


def test_refund_and_interim_payment() -> None:
    source = data(
        sale(1_100_000),
        purchase(3_300_001),
        interim_national=10_000,
        interim_local=2_800,
    )
    totals = run(source).totals
    # 仕入税額 234,000 − 売上税額 78,000。還付は 1 円単位
    assert (totals.national, totals.national_refund) == (0, 156_000)
    assert (totals.local, totals.local_refund) == (0, 44_000)
    assert (totals.interim_national_refund, totals.interim_local_refund) == (10_000, 2_800)
    assert totals.balance == -(156_000 + 44_000 + 12_800)
    assert totals.annual == -200_000


def test_refund_keeps_every_yen() -> None:
    totals = run(data(sale(1_100_000), purchase(1_111_111))).totals
    assert totals.national_refund == 78_787 - 78_000
    assert totals.local_refund == 787 * 22 // 78


def test_payment_after_interim_payment() -> None:
    totals = run(data(sale(11_000_000), interim_national=300_000, interim_local=80_000)).totals
    assert (totals.national_payable, totals.local_payable) == (480_000, 140_000)


def test_more_returned_than_purchased() -> None:
    returned = line(220_000, side="PURCHASE_RETURN")
    totals = run(data(sale(11_000_000), purchase(110_000), returned)).totals
    assert (totals.credit, totals.excess) == (0, 7_800)
    assert totals.national == 787_800


def test_export_sales_carry_no_tax() -> None:
    export = sale(5_000_000, treatment="EXPORT", rate_kind=None)
    result = run(data(sale(1_100_000), export, purchase(110_000)))
    assert result.totals.tax == 78_000
    assert isinstance(result.detail, StandardDetail)
    assert result.detail.taxable_sales == 6_000_000


def test_full_credit_needs_95_percent() -> None:
    def source(exempt: int) -> TaxInput:
        return data(
            sale(10_450_000),
            sale(exempt, treatment="EXEMPT", rate_kind=None),
            purchase(1_100_000),
        )

    assert run(source(500_000)).totals.credit == 78_000
    assert stops(source(500_001)) == (StopReason.PARTIAL_INPUT_CREDIT,)


def test_full_credit_needs_500_million_or_less() -> None:
    assert run(data(sale(550_000_000), purchase(1_100))).totals.credit == 78
    assert stops(data(sale(550_000_002), purchase(1_100))) == (StopReason.PARTIAL_INPUT_CREDIT,)


def test_500_million_is_annualized() -> None:
    """4 月 1 日からの 9 か月では、3 億 7,500 万円が 1 年分の 5 億円にあたる。"""

    def source(gross: int) -> TaxInput:
        return data(sale(gross), purchase(1_100), taxable_from=date(2026, 4, 1))

    assert run(source(412_500_000)).totals.credit == 78
    assert stops(source(412_500_002)) == (StopReason.PARTIAL_INPUT_CREDIT,)


def test_partial_credit_does_not_matter_without_purchases() -> None:
    source = data(sale(1_100_000), sale(9_000_000, treatment="EXEMPT", rate_kind=None))
    assert run(source).totals.national == 78_000


@pytest.mark.parametrize(("year", "limit"), [(2026, 1_000_000_000), (2027, 100_000_000)])
def test_limit_of_transitional_purchases_from_one_partner(year: int, limit: int) -> None:
    on = date(year, 5, 1)

    def source(amount: int) -> TaxInput:
        first = purchase(limit, on, invoice_status="TRANSITIONAL", partner_key="a")
        return data(
            sale(110_000_000, on),
            first,
            replace(first, gross=amount),
            replace(first, partner_key="b"),
            year=year,
        )

    assert isinstance(calculate(source(0), BOOK), TaxResult)
    assert stops(source(1)) == (StopReason.TRANSITIONAL_PARTNER_LIMIT,)


@pytest.mark.parametrize("answer", [Answer.EXISTS, None])
def test_sales_outside_the_books_stop_the_calculation(answer: Answer | None) -> None:
    source = data(sale(1_100_000), other_taxable_sales=answer)
    assert stops(source) == (StopReason.OTHER_TAXABLE_SALES,)


# 簡易課税


def simplified(*sales: tuple[int | None, int], **changes: Any) -> TaxInput:
    lines = [sale(gross, simplified_category=c) for c, gross in sales]
    return data(*lines, method=Method.SIMPLIFIED, **changes)


def detail_of(source: TaxInput) -> SimplifiedDetail:
    detail = run(source).detail
    assert isinstance(detail, SimplifiedDetail)
    return detail


@pytest.mark.parametrize(
    ("category", "credit"),
    [(1, 702_000), (2, 624_000), (3, 546_000), (4, 468_000), (5, 390_000), (6, 312_000)],
)
def test_single_category(category: int, credit: int) -> None:
    result = run(simplified((category, 11_000_000)))
    assert result.totals.credit == credit


def test_75_percent_of_one_category() -> None:
    at = detail_of(simplified((1, 8_250_000), (5, 2_750_000)))
    below = detail_of(simplified((1, 8_249_989), (5, 2_750_011)))
    assert at.chosen.categories == (1,)
    assert at.chosen.total == 702_000
    assert below.chosen.categories == ()


def test_75_percent_of_two_categories() -> None:
    """第 1 種 50%、第 2 種 30%、第 5 種 20%。高い方の 90% と、残りに 80%。"""
    source = simplified((1, 5_500_000), (2, 3_300_000), (5, 2_200_000))
    detail = detail_of(source)
    assert detail.chosen.categories == (1, 2)
    assert detail.chosen.total == 390_000 * 90 // 100 + 390_000 * 80 // 100
    assert [(f.categories, f.total) for f in detail.formulas] == [
        ((), 351_000 + 187_200 + 78_000),
        ((1, 2), detail.chosen.total),
    ]


def test_unclassified_sales_use_the_lowest_ratio() -> None:
    found = detail_of(simplified((1, 5_500_000), (None, 5_500_000), (4, 1_100_000)))
    classified = detail_of(simplified((1, 5_500_000), (4, 6_600_000)))
    assert found.chosen == classified.chosen


def test_unclassified_returns_reduce_the_highest_ratio() -> None:
    source = simplified((1, 5_500_000), (4, 5_500_000))
    unknown = line(1_100_000, side="SALE_RETURN")
    known = replace(unknown, simplified_category=1)
    assert (
        detail_of(replace(source, lines=(*source.lines, unknown))).tax_by_category
        == detail_of(replace(source, lines=(*source.lines, known))).tax_by_category
    )


def test_simplified_needs_a_category() -> None:
    with pytest.raises(ConsumptionTaxInputError):
        calculate(simplified((None, 1_100_000)), BOOK)


# 2027-04-01 から 2029-03-31 の飲食料品


def food(gross: int, on: date, **changes: Any) -> TaxLine:
    return sale(gross, on, rate_kind="REDUCED_FOOD", **changes)


@pytest.mark.parametrize(
    ("on", "rate"),
    [
        (date(2027, 3, 31), REDUCED),
        (date(2027, 4, 1), FOOD),
        (date(2029, 3, 31), FOOD),
        (date(2029, 4, 1), REDUCED),
    ],
)
def test_rate_of_food(on: date, rate: Rate) -> None:
    assert list(run(data(food(1_010_000, on), year=on.year)).columns) == [rate]


def test_food_at_one_percent() -> None:
    result = run(data(food(1_010_000, date(2027, 4, 1)), year=2027))
    column = result.columns[FOOD]
    assert (column.base, column.tax) == (1_000_000, 7_800)
    assert (result.totals.national, result.totals.local) == (7_800, 2_200)


# 返品などが売上を超えた事業区分と、貸倒れの回収だけの税率。
# 出典は docs/tax/consumption-tax/simplified.md


def returned(category: int, gross: int, **changes: Any) -> TaxLine:
    return line(gross, side="SALE_RETURN", simplified_category=category, **changes)


def notices(source: TaxInput) -> list[str]:
    return simplified_tax_notices(to_contract(run(source)))


def last_credit(source: TaxInput) -> int:
    """根拠の最後の行の、控除の額。"""
    return [s.result for s in run(source).steps if s.target == "totals.credit"][-1]


def test_returns_over_the_sales_count_as_zero() -> None:
    source = simplified((1, 5_500_000), (3, 110_000))
    source = replace(source, lines=(*source.lines, returned(3, 330_000)))
    result = run(source)
    # 390,000 + 7,800 − 23,400 = 374,400。第 3 種を 0 円とするので、全部が 90%
    assert result.columns[STANDARD].basis == 374_400
    assert result.totals.credit == last_credit(source) == 336_960
    detail = detail_of(source)
    assert detail.tax_by_category == {(STANDARD, 1): 390_000, (STANDARD, 3): 0}
    # 売上は、75% の判定と申告書の欄に使うので、負のまま持つ
    assert detail.sales_by_category[STANDARD, 3] == -200_000
    [notice] = notices(source)
    assert notice.startswith("第 3 種の事業で、返品や値引きが売上を超えています")


def test_returns_over_the_sales_are_judged_for_each_rate() -> None:
    """第 3 種は、7.8% では負、6.24% では正。合計は正でも、7.8% の分だけを 0 円とする。"""
    food: dict[str, Any] = {"rate_kind": "REDUCED_FOOD"}
    source = data(
        sale(1_100_000, simplified_category=5),
        returned(3, 110_000),
        sale(1_080_000, simplified_category=3, **food),
        sale(1_080_000, simplified_category=5, **food),
        method=Method.SIMPLIFIED,
    )
    principle = detail_of(source).formulas[0].credits
    # 7.8%：(78,000 − 7,800) × 50%。6.24%：124,800 × (62,400 × 70% + 62,400 × 50%) ÷ 124,800
    assert principle == {STANDARD: 35_100, REDUCED: 74_880}
    assert last_credit(source) == run(source).totals.credit


def test_two_types_formula_uses_the_same_total() -> None:
    source = simplified((1, 5_500_000), (2, 3_300_000), (5, 1_100_000))
    source = replace(source, lines=(*source.lines, returned(5, 2_200_000)))
    [found] = [f for f in detail_of(source).formulas if f.categories == (1, 2)]
    # 基礎は 390,000 + 234,000 + 78,000 − 156,000 = 546,000。区分ごとの税額の合計は 624,000
    assert run(source).columns[STANDARD].basis == 546_000
    assert found.total == 546_000 * (351_000 + 187_200) // 624_000
    assert last_credit(source) == run(source).totals.credit


def recovery(gross: int) -> TaxLine:
    return line(gross, side="BAD_DEBT_RECOVERY", rate_kind="REDUCED_FOOD")


def test_recovery_without_sales_uses_the_only_category() -> None:
    source = simplified((5, 1_100_000))
    source = replace(source, lines=(*source.lines, recovery(108_000)))
    result = run(source)
    assert (result.columns[REDUCED].basis, result.columns[REDUCED].credit) == (6_240, 3_120)
    assert last_credit(source) == result.totals.credit
    assert notices(source) == []


def test_recovery_without_sales_is_undecided_for_two_categories() -> None:
    source = simplified((1, 1_100_000), (5, 1_100_000))
    source = replace(source, lines=(*source.lines, recovery(108_000)))
    assert detail_of(source).formulas[0].credits[REDUCED] == 0
    [notice] = notices(source)
    assert "貸倒れの回収だけがある税率（8%）" in notice


def test_only_category_is_rounded_once() -> None:
    """付表5-3 の⑤は、④ × みなし仕入率。加重平均の式を通すと、切り捨てが 2 回になる。"""
    result = run(simplified((5, 1_100_027)))
    assert (result.columns[STANDARD].basis, result.totals.credit) == (78_000, 39_000)
    assert last_credit(simplified((5, 1_100_027))) == 39_000


@given(st.integers(1, 6), st.integers(1, 50_000_000), st.integers(0, 60_000_000))
def test_only_category_credit_is_the_basis_times_the_ratio(
    category: int, gross: int, back: int
) -> None:
    source = simplified((category, gross))
    source = replace(source, lines=(*source.lines, returned(category, back), recovery(54_321)))
    ratio = {1: 90, 2: 80, 3: 70, 4: 60, 5: 50, 6: 40}[category]
    for column in run(source).columns.values():
        assert column.credit == column.basis * ratio // 100
    assert notices(source) == []


def test_only_category_with_returns_over_the_sales_has_no_notice() -> None:
    """1 つだけなら、事業区分ごとの欄を書かないので、確かめる点が無い。"""
    food: dict[str, Any] = {"rate_kind": "REDUCED_FOOD"}
    source = simplified((5, 1_100_000))
    lines = (sale(108_000, simplified_category=5, **food), returned(5, 216_000, **food))
    assert notices(replace(source, lines=(*source.lines, *lines))) == []


def test_cancelled_category_is_not_counted() -> None:
    """取り消した売上だけの第 1 種は数えない。売上と同じ額を返品された第 1 種は数える。"""
    source = simplified((1, 1_100_000), (5, 1_100_000))
    cancelled = replace(source, lines=(*source.lines, sale(-1_100_000, simplified_category=1)))
    cancelled = replace(cancelled, lines=(*cancelled.lines, recovery(108_000)))
    assert run(cancelled).columns[REDUCED].credit == 3_120
    assert set(detail_of(cancelled).tax_by_category) == {(STANDARD, 5)}
    assert notices(cancelled) == []

    back = replace(source, lines=(*source.lines, returned(1, 1_100_000), recovery(108_000)))
    assert set(detail_of(back).tax_by_category) == {(STANDARD, 1), (STANDARD, 5)}
    assert len(notices(back)) == 1

    nothing = simplified((1, 1_100_000))
    nothing = replace(nothing, lines=(*nothing.lines, sale(-1_100_000, simplified_category=1)))
    assert run(nothing).totals.balance == 0


def test_two_types_formula_does_not_credit_recovery_without_sales() -> None:
    source = simplified((1, 5_500_000), (2, 3_300_000), (5, 2_200_000))
    source = replace(source, lines=(*source.lines, recovery(108_000)))
    credits = {f.categories: f.credits[REDUCED] for f in detail_of(source).formulas}
    assert credits[()] == credits[1, 2] == 0
    [notice] = notices(source)
    assert "2 種類の事業で 75% 以上" in notice


def test_ordinary_years_have_no_notice() -> None:
    assert notices(SIMPLIFIED) == notices(GENERAL) == notices(SPECIAL) == []
    source = simplified((1, 5_500_000), (3, 330_000))
    assert notices(replace(source, lines=(*source.lines, returned(3, 330_000)))) == []


def as_closed_before(source: TaxInput, change: Callable[[Any], None]) -> list[str]:
    """前の計算で締めた決算の値に直したときの、確かめる点。"""
    saved = to_contract(run(source)).model_dump()
    change(saved)
    return simplified_tax_notices(ConsumptionTaxResult.model_validate(saved))


def test_closings_made_by_the_old_calculation_are_reported() -> None:
    """前の計算で締めた決算は変わらないので、締め直しを案内する。"""

    def negative(saved: Any) -> None:
        saved["simplified"]["categories"][1]["tax_amount"] = -15_600

    def no_credit(saved: Any) -> None:
        saved["rates"][0]["credit_amount"] = 0

    over = simplified((1, 5_500_000), (3, 110_000))
    over = replace(over, lines=(*over.lines, returned(3, 330_000)))
    only = simplified((5, 1_100_000))
    only = replace(only, lines=(*only.lines, recovery(108_000)))
    for source, change in ((over, negative), (only, no_credit)):
        [notice] = as_closed_before(source, change)
        assert "決算を締め直して" in notice


@pytest.mark.parametrize(
    "changes", [{"uses_special": True}, {"method": Method.SIMPLIFIED}], ids=["special", "simple"]
)
def test_tax_on_food_is_fully_credited(changes: dict[str, Any]) -> None:
    on = date(2027, 4, 1)
    lines = (food(1_010_000, on, simplified_category=2), sale(1_100_000, on, simplified_category=5))
    columns = run(data(*lines, year=2027, **changes)).columns
    assert columns[FOOD].credit == columns[FOOD].tax == 7_800
    assert columns[STANDARD].credit < columns[STANDARD].tax


def test_food_bought_before_the_cut_keeps_its_rate() -> None:
    source = data(
        food(1_010_000, date(2027, 4, 1)),
        purchase(1_080_000, date(2027, 3, 31), rate_kind="REDUCED_FOOD"),
        year=2027,
    )
    assert run(source).totals.national_refund == 62_400 - 7_800


# 税抜経理


@pytest.mark.parametrize(
    ("changes", "tax"),
    [
        ({}, 100),
        ({"invoice_status": "QUALIFIED"}, 100),
        ({"invoice_status": "NONE"}, 0),
        ({"invoice_status": "TRANSITIONAL"}, 80),
        ({"stated_tax": 101}, 101),
        ({"stated_tax": 101, "invoice_status": "TRANSITIONAL"}, 80),
    ],
)
def test_split_line(changes: dict[str, Any], tax: int) -> None:
    found = split_line(1_109, "STANDARD", date(2026, 9, 30), BOOK, **changes)
    assert (found.net, found.tax) == (1_109 - tax, tax)


def entry(source: TaxInput, **values: Any) -> dict[tuple[str, str], int]:
    lines = settlement_entry(run(source).totals, **values)
    return {(x.side, x.role): x.amount for x in lines}


def test_settlement_when_tax_included() -> None:
    source = data(sale(11_000_000))
    assert entry(source, tax_excluded=False, interim_paid=400_000) == {
        ("DEBIT", "TAX_EXPENSE"): 600_000,
        ("CREDIT", "TAX_PAYABLE"): 600_000,
    }
    refund = data(sale(1_100_000), purchase(3_300_000))
    assert entry(refund, tax_excluded=False) == {
        ("DEBIT", "TAX_RECEIVABLE"): 200_000,
        ("CREDIT", "OTHER_INCOME"): 200_000,
    }


def test_settlement_when_tax_excluded() -> None:
    source = data(sale(11_000_000), purchase(5_500_000))
    found = entry(
        source, tax_excluded=True, interim_paid=100_000, output_tax=1_000_005, input_tax=500_000
    )
    assert found == {
        ("DEBIT", "OUTPUT_TAX"): 1_000_005,
        ("CREDIT", "INPUT_TAX"): 500_000,
        ("CREDIT", "INTERIM_TAX_ASSET"): 100_000,
        ("CREDIT", "TAX_PAYABLE"): 400_000,
        ("CREDIT", "OTHER_INCOME"): 5,
    }
    short = entry(source, tax_excluded=True, output_tax=999_990, input_tax=500_000)
    assert short["DEBIT", "OTHER_EXPENSE"] == 10


# 方法の比較


def test_compare() -> None:
    source = data(sale(4_800_000, simplified_category=5), purchase(1_100_000))
    person = liability(is_registered=True)
    found = compare(source, person, BOOK, has_simplified_notice=False)
    assert [(c.method, c.uses_special, c.available) for c in found] == [
        (Method.STANDARD, False, True),
        (Method.SIMPLIFIED, False, False),
        (Method.STANDARD, True, True),
    ]
    assert found[2].annual == 87_100
    noticed = compare(source, person, BOOK, has_simplified_notice=True)
    assert [c.available for c in noticed] == [False, True, True]


def test_compare_keeps_methods_that_stop() -> None:
    source = data(
        sale(1_100_000), sale(900_000, treatment="EXEMPT", rate_kind=None), purchase(110_000)
    )
    standard, special = compare(
        source, liability(is_registered=True), BOOK, has_simplified_notice=False
    )
    assert standard.annual is None
    assert standard.stopped == (StopReason.PARTIAL_INPUT_CREDIT,)
    assert special.annual is not None


# 入力の検査と、いつも成り立つこと


@pytest.mark.parametrize(
    "source",
    [
        data(sale(1_100, rate_kind=None)),
        data(sale(1_100), purchase(1_100, invoice_status=None)),
        data(taxable_from=date(2025, 1, 1)),
        data(interim_national=-1),
    ],
)
def test_wrong_input(source: TaxInput) -> None:
    with pytest.raises(ConsumptionTaxInputError):
        calculate(source, BOOK)


def test_partner_is_not_shown() -> None:
    assert "secret" not in repr(purchase(1, partner_key="secret"))


@pytest.mark.parametrize("method", list(Method))
def test_no_lines(method: Method) -> None:
    assert run(data(method=method)).totals.balance == 0


amounts = st.integers(1, 30_000_000)
kinds = st.sampled_from(["STANDARD", "REDUCED_FOOD", "REDUCED_NEWSPAPER"])
days = st.dates(date(2026, 1, 1), date(2028, 12, 31))
some_lines = st.lists(
    st.one_of(
        st.builds(
            lambda g, k, c: sale(g, rate_kind=k, simplified_category=c),
            amounts,
            kinds,
            st.integers(1, 6),
        ),
        st.builds(
            lambda g, k, i: purchase(g, rate_kind=k, invoice_status=i),
            amounts,
            kinds,
            st.sampled_from(["QUALIFIED", "TRANSITIONAL"]),
        ),
        st.builds(lambda g, k: line(g, side="PURCHASE_RETURN", rate_kind=k), amounts, kinds),
        st.builds(
            lambda g, k, c: line(g, side="SALE_RETURN", rate_kind=k, simplified_category=c),
            amounts,
            kinds,
            st.one_of(st.none(), st.integers(1, 6)),
        ),
        st.builds(lambda g, k: line(g, side="BAD_DEBT_RECOVERY", rate_kind=k), amounts, kinds),
    ),
    max_size=8,
)


@given(some_lines, st.randoms())
def test_order_does_not_matter(lines: list[TaxLine], random: Any) -> None:
    shuffled = list(lines)
    random.shuffle(shuffled)
    first, second = (calculate(data(*x), BOOK) for x in (lines, shuffled))
    if isinstance(first, TaxResult) and isinstance(second, TaxResult):
        assert first.totals == second.totals
    else:
        assert first == second


@given(some_lines, amounts, amounts, amounts, st.booleans())
def test_settlement_balances(
    lines: list[TaxLine], output_tax: int, input_tax: int, paid: int, tax_excluded: bool
) -> None:
    result = calculate(data(*lines), BOOK)
    if isinstance(result, Stopped):
        return
    found = settlement_entry(
        result.totals,
        tax_excluded=tax_excluded,
        interim_paid=paid,
        output_tax=output_tax,
        input_tax=input_tax,
    )
    assert sum(x.amount if x.side == "DEBIT" else -x.amount for x in found) == 0
    assert all(x.amount > 0 for x in found)


@given(amounts, kinds, days)
def test_split_keeps_the_total(gross: int, kind: Any, on: date) -> None:
    found = split_line(gross, kind, on, BOOK, invoice_status="TRANSITIONAL")
    assert found.net + found.tax == gross
    assert 0 <= found.tax <= gross // 11


@given(st.lists(st.tuples(st.integers(1, 6), amounts), min_size=1, max_size=6))
def test_simplified_credit_stays_between_the_ratios(sales: list[tuple[int, int]]) -> None:
    source = simplified(*sales)
    result = run(source)
    detail = result.detail
    assert isinstance(detail, SimplifiedDetail)
    tax = result.totals.tax
    # 事業区分ごとの切捨てで、低い方は 7 円まで下回る
    assert tax * 40 // 100 - 7 <= detail.chosen.total <= tax * 90 // 100
    assert detail.chosen.total == max(f.total for f in detail.formulas)


@pytest.mark.parametrize(
    ("lines", "inventory", "credit"),
    [
        # 経過措置の税額が 1 円に満たない
        ([purchase(15), purchase(1, invoice_status="TRANSITIONAL")], (), 1),
        # 経過措置の仕入れが、返品と打ち消し合う
        (
            [
                purchase(220_000),
                purchase(55_000, invoice_status="TRANSITIONAL"),
                line(55_000, side="PURCHASE_RETURN", invoice_status="TRANSITIONAL"),
            ],
            (),
            15_600,
        ),
        # 経過措置の税額が、棚卸資産の調整と打ち消し合う
        (
            [purchase(220_000), purchase(55_000, invoice_status="TRANSITIONAL")],
            (InventoryAdjustment(-44_000, "STANDARD", date(2026, 5, 1)),),
            15_600,
        ),
    ],
)
def test_last_step_is_the_credit(
    lines: list[TaxLine], inventory: tuple[InventoryAdjustment, ...], credit: int
) -> None:
    """足す額が 0 でも、根拠の最後の行は、控除対象仕入税額の合計になる。"""
    result = run(data(sale(1_100_000), *lines, inventory=inventory))
    assert result.columns[STANDARD].credit == credit
    last = [s for s in result.steps if s.target == "columns.7.8%.credit"][-1]
    assert last.formula.startswith("控除対象仕入税額（7.8%）")
    assert last.result == credit


@given(some_lines, st.sampled_from([{}, {"uses_special": True}, {"method": Method.SIMPLIFIED}]))
def test_steps_name_the_result_they_explain(lines: list[TaxLine], changes: dict[str, Any]) -> None:
    if changes.get("method"):
        lines = [x for x in lines if x.side in ("SALE", "SALE_RETURN", "BAD_DEBT_RECOVERY")]
        if not any(x.side == "SALE" for x in lines):
            return
    result = calculate(data(*lines, **changes), BOOK)
    if isinstance(result, Stopped):
        return
    columns = {f"{rate.national / 100:g}%": column for rate, column in result.columns.items()}
    last = {step.target: step.result for step in result.steps}
    for target, amount in last.items():
        group, _, rest = target.partition(".")
        name, _, item = rest.rpartition(".")
        found = getattr(columns[name], item) if group == "columns" else getattr(result.totals, rest)
        assert found == amount, target
