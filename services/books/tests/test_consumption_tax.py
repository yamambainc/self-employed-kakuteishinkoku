"""消費税。期待値の出典を、それぞれの隣に書く。"""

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
    sheets,
    special_code,
    split_line,
    taxable_sales,
)
from hypothesis import given
from hypothesis import strategies as st
from taxrules import RuleBook, read_rules

BOOK = RuleBook(read_rules())
REDUCED, STANDARD, FOOD = Rate(624, 800), Rate(780, 1000), Rate(78, 100)


def line(gross: int, on: date = date(2026, 5, 1), side: Any = "SALE", **changes: Any) -> TaxLine:
    values: dict[str, Any] = {
        "side": side,
        "treatment": "TAXABLE",
        "entry_date": on,
        "tax_date": on,
        "gross": gross,
        "rate_kind": "STANDARD",
    }
    if side.startswith("PURCHASE"):
        values["invoice_status"] = "QUALIFIED"
    return TaxLine(**(values | changes))


def sale(gross: int, on: date = date(2026, 5, 1), **changes: Any) -> TaxLine:
    return line(gross, on, "SALE", **changes)


def purchase(gross: int, on: date = date(2026, 5, 1), **changes: Any) -> TaxLine:
    return line(gross, on, "PURCHASE", **changes)


def data(*lines: TaxLine, year: int = 2026, **changes: Any) -> TaxInput:
    values: dict[str, Any] = {"method": Method.STANDARD, "taxable_from": date(year, 1, 1)}
    return TaxInput(year=year, lines=lines, **(values | changes))


def run(source: TaxInput) -> TaxResult:
    result = calculate(source, BOOK)
    assert isinstance(result, TaxResult), result
    return result


def stops(source: TaxInput) -> tuple[StopReason, ...]:
    result = calculate(source, BOOK)
    assert isinstance(result, Stopped)
    return result.reasons


# 国税庁 令和 8 年分 消費税の手引き（一般用）16〜35 ページの記載例

GENERAL = data(
    sale(13_110_000, rate_kind="REDUCED_FOOD"),
    sale(9_270_000),
    sale(280_000),
    sale(350_000, treatment="EXEMPT", rate_kind=None),
    purchase(8_736_000, rate_kind="REDUCED_FOOD"),
    purchase(7_690_000),
    purchase(1_375_100, date(2026, 9, 30), invoice_status="TRANSITIONAL"),
    purchase(549_900, date(2026, 10, 1), invoice_status="TRANSITIONAL"),
    base_period_sales=19_951_456,
    inventory=(InventoryAdjustment(1_741_000, "STANDARD", date(2025, 12, 1)),),
)


def test_general_example() -> None:
    found = sheets(run(GENERAL))
    assert found["SHA010-1"] == {
        "G01": 20_819_000,
        "G02": 1_434_529,
        "G04": 1_278_788,
        "G07": 1_278_788,
        "G09": 155_700,
        "G11": 155_700,
        "G15": 20_820_706,
        "G16": 21_170_706,
        "G18": 155_700,
        "G20": 43_900,
        "G22": 43_900,
        "G26": 199_600,
        "G27": 19_951,
        "G29": 2,
        "G30": 2,
        "G31": 2,
        "G32": 2,
        "G33": 2,
        "G34": 3,
    }
    assert found["SHA010-2"] == {
        "G02": 20_819_000,
        "G06": 12_138_888,
        "G07": 8_681_818,
        "G08": 20_820_706,
        "G12": 1_434_529,
        "G16": 757_411,
        "G17": 677_118,
        "G21": 155_700,
        "G24": 155_700,
    }
    assert found["SHB017"] == {
        "G01": 12_138_000,
        "G02": 12_138_888,
        "G03": 757_411,
        "G05": 504_746,
        "G09": 504_746,
        "G10": 8_681_000,
        "G11": 8_681_818,
        "G13": 677_118,
        "G15": 774_042,
        "G20": 774_042,
        "G21": 20_819_000,
        "G22": 20_820_706,
        "G24": 1_434_529,
        "G26": 1_278_788,
        "G31": 1_278_788,
        "G33": 155_700,
        "G35": 155_700,
        "G37": 43_900,
    }
    assert found["SHB033"] == {
        "G01": 12_138_888,
        "G02": 8_736_000,
        "G03": 504_746,
        "G08": 504_746,
        "G09": 504_746,
        "G17": 504_746,
        "G20": 8_681_818,
        "G21": 7_690_000,
        "G22": 545_290,
        "G23": 1_925_000,
        "G24": 105_300,
        "G28": 123_452,
        "G29": 774_042,
        "G30": 774_042,
        "G38": 774_042,
        "G41": 20_820_706,
        "G44": 20_820_706,
        "G45": 20_820_706,
        "G46": 350_000,
        "G47": 21_170_706,
        "G48": 16_426_000,
        "G49": 1_050_036,
        "G50": 1_925_000,
        "G51": 105_300,
        "G55": 123_452,
        "G56": 1_278_788,
        "G57": 1_278_788,
        "G65": 1_278_788,
        "C01": "98.3",
    }


# 国税庁 令和 8 年分 消費税の手引き（簡易課税用）16〜37 ページの記載例

SIMPLIFIED = data(
    sale(10_240_000, rate_kind="REDUCED_FOOD", simplified_category=2),
    sale(7_680_000, simplified_category=2),
    sale(280_000, simplified_category=4),
    method=Method.SIMPLIFIED,
    base_period_sales=14_951_456,
)


def test_simplified_example() -> None:
    found = sheets(run(SIMPLIFIED))
    first = found["SHA020-1"]
    assert (first["G01"], first["G02"], first["G04"]) == (16_717_000, 1_156_022, 924_817)
    assert (first["G09"], first["G20"], first["G26"]) == (231_200, 65_200, 296_400)
    assert (first["G15"], first["G16"]) == (16_717_844, 14_951_456)
    assert (first["G34"], first["G36"], first["G39"]) == (16_463, 255, 1)
    assert (first["C02"], first["C04"]) == ("98.4", "1.5")
    assert "G35" not in first
    one, two = found["SHB067-1"], found["SHB067-2"]
    assert (one["G17"], one["G24"], one["G31"]) == (9_481_481, 7_236_363, 16_717_844)
    assert (one["G19"], one["G26"], one["G33"]) == (9_481_481, 6_981_818, 16_463_299)
    assert (one["G28"], one["G35"]) == (254_545, 254_545)
    assert (one["G40"], one["G47"], one["G54"]) == (591_644, 544_581, 1_136_225)
    assert (one["G49"], one["G56"]) == (19_854, 19_854)
    assert (one["G38"], one["G45"], one["G52"]) == (591_644, 564_435, 1_156_079)
    assert two == {
        "G01": 473_291,
        "G02": 447_554,
        "G03": 920_845,
        "G04": 2,
        "G05": 473_291,
        "G06": 451_526,
        "G07": 924_817,
        "G53": 473_291,
        "G54": 451_526,
        "G55": 924_817,
    }
    four = found["SHB047"]
    assert (four["G05"], four["G13"], four["G21"]) == (473_291, 451_526, 924_817)
    assert (four["G26"], four["G28"], four["G30"]) == (231_200, 231_200, 65_200)


# 国税庁 2 割特例用の手引き 4〜7 ページの記載例。4 月 1 日に登録した人

SPECIAL = data(
    sale(2_099_120, date(2026, 2, 1)),
    sale(6_609_330, date(2026, 6, 1)),
    line(35_900, date(2026, 5, 1), "SALE_RETURN", tax_date=date(2026, 3, 31)),
    line(192_900, date(2026, 7, 1), "SALE_RETURN", tax_date=date(2026, 4, 1)),
    taxable_from=date(2026, 4, 1),
    uses_special=True,
    base_period_sales=8_321_760,
)


def test_special_example() -> None:
    found = sheets(run(SPECIAL))
    first = found["SHA010-1"]
    assert (first["G01"], first["G02"]) == (6_008_000, 468_624)
    assert (first["G04"], first["G05"], first["G07"]) == (363_956, 13_678, 377_634)
    assert (first["G09"], first["G20"], first["G26"]) == (90_900, 25_600, 116_500)
    assert (first["G27"], first["G34"]) == (8_321, 8)
    assert found["SHA010-2"]["G19"] == 13_678
    assert found["SHB070"] == {
        "G09": 6_008_481,
        "G10": 6_008_000,
        "G11": 468_624,
        "G13": 13_678,
        "G14": 454_946,
        "G15": 363_956,
        "G17": 6_008_481,
        "G18": 6_008_000,
        "G19": 468_624,
        "G21": 13_678,
        "G22": 454_946,
        "G23": 363_956,
    }


def test_special_on_the_simplified_form() -> None:
    first = sheets(run(replace(SPECIAL, method=Method.SIMPLIFIED)))["SHA020-1"]
    assert (first["G40"], first["G16"], first["G26"]) == (1, 8_321_760, 116_500)
    assert "G39" not in first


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
    found = sheets(run(source))
    assert found["SHA010-1"]["G08"] == found["SHA010-1"]["G17"] == 156_000
    assert found["SHA010-2"]["G21"] == -156_000
    assert found["SHA010-1"]["G26"] == totals.balance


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
    found = sheets(result)
    assert found["SHB067-1"]["G13"] == category
    assert "SHB067-2" not in found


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
    two = sheets(run(source))["SHB067-2"]
    assert two["G38"] == two["G55"] == detail.chosen.total
    assert two["G03"] == 351_000 + 187_200 + 78_000
    assert "G04" not in two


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


def test_forms_after_2026_are_not_defined() -> None:
    with pytest.raises(ConsumptionTaxInputError):
        sheets(run(data(sale(1_100_000, date(2027, 1, 1)), year=2027)))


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
    result = run(data(method=method))
    assert result.totals.balance == 0
    assert sheets(result)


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
        st.builds(lambda g, k: line(g, side="SALE_RETURN", rate_kind=k), amounts, kinds),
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


@given(some_lines, st.sampled_from([{}, {"uses_special": True}, {"method": Method.SIMPLIFIED}]))
def test_steps_name_the_result_they_explain(lines: list[TaxLine], changes: dict[str, Any]) -> None:
    if changes.get("method"):
        lines = [x for x in lines if x.side == "SALE"]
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
