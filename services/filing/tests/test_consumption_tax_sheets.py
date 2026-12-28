"""消費税の計算の結果と、申告書と付表の欄の対応。期待値の出典を、それぞれの隣に書く。"""

import json
import re
from dataclasses import replace
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest
from books.domain.consumption_tax import InventoryAdjustment, Method, Stopped, TaxInput, calculate
from books.usecase.consumption_tax_result import to_contract
from closing_contract import model as m
from closing_contract import simplified_tax_notices
from consumption_tax_examples import (
    BOOK,
    GENERAL,
    SIMPLIFIED,
    SPECIAL,
    data,
    line,
    pair,
    purchase,
    run,
    sale,
    varied,
)
from filing.forms import consumption_tax as fields
from filing.forms.definition import load

SAVED = json.loads(
    (Path(__file__).parent / "fixtures/contract-1.1/consumption-tax-sheets.json").read_text(
        encoding="utf8"
    )
)


def closed(source: TaxInput) -> m.ConsumptionTax:
    """books が決算に入れる値。"""
    result = run(source)
    return m.ConsumptionTax(
        status="CALCULATED",
        reason=None,
        liability_checked=True,
        base_period_sales_amount=source.base_period_sales,
        interim_national_amount=source.interim_national,
        interim_local_amount=source.interim_local,
        method=result.method.value,
        special_code=None,
        annual_amount=result.totals.annual,
        balance_amount=result.totals.balance,
        result=to_contract(result),
    )


# 返品などが売上を超えた事業区分のある入力。保存した値は、超えた分を負のまま計算したもの
RETURNS_OVER_SALES = {f"varied-{n}" for n in (5, 27, 34, 50, 60, 68, 75, 76)}


# 事業区分が 1 つの入力。保存した値は、切り捨てを 2 回していたので、控除が 1 円少ない
ROUNDED_TWICE = {"varied-57"}


def run_contract(source: TaxInput) -> m.ConsumptionTaxResult:
    return to_contract(run(source))


def sheets(source: TaxInput) -> dict[str, Any]:
    # 保存した決算を読んだときと同じ形にする
    saved = closed(source).model_dump_json()
    return fields.sheets(m.ConsumptionTax.model_validate_json(saved), source.year)


# 欄の割り当てが books にあったときの値


def _saved_inputs() -> dict[str, TaxInput]:
    found = {
        "general": GENERAL,
        "simplified": SIMPLIFIED,
        "special": SPECIAL,
        "special-simplified": replace(SPECIAL, method=Method.SIMPLIFIED),
        **{f"empty-{method.value}": data(method=method) for method in Method},
        **{f"pair-{a}-{b}": pair(a, b) for a, b in combinations(range(1, 7), 2)},
    }
    numbers = (int(n.removeprefix("varied-")) for n in SAVED if n.startswith("varied-"))
    return found | {f"varied-{n}": varied(n) for n in numbers}


@pytest.mark.parametrize(("name", "source"), _saved_inputs().items(), ids=_saved_inputs())
def test_sheets_are_the_same_as_before(name: str, source: TaxInput) -> None:
    found = sheets(source)
    if name in ROUNDED_TWICE:
        after, before = found["SHB067-1"], SAVED[name]["SHB067-1"]
        # ⑤ = ④ × みなし仕入率。1 円未満は 1 回だけ切り捨てる
        ratio = {1: 90, 2: 80, 3: 70, 4: 60, 5: 50, 6: 40}[after["G13"]]
        assert after["G15"] == after["G08"] * ratio // 100 == before["G15"] + 1
        assert after | {"G15": 0, "G16": 0} == before | {"G15": 0, "G16": 0}
        return
    if name not in RETURNS_OVER_SALES:
        assert found == SAVED[name]
        return
    # 超えた分を 0 円とするので、控除と、その区分の税額が変わる。売上の欄は変わらない
    [notice, *_] = simplified_tax_notices(run_contract(source))
    assert "売上を超えています" in notice
    assert found != SAVED[name]
    sales = [f"G{n}" for n in range(17, 38)]
    before, after = (x["SHB067-1"] for x in (SAVED[name], found))
    assert [after.get(k) for k in sales] == [before.get(k) for k in sales]


def test_every_saved_sheet_is_compared() -> None:
    assert set(_saved_inputs()) == set(SAVED)
    assert not any(isinstance(calculate(x, BOOK), Stopped) for x in _saved_inputs().values())


# 国税庁 令和 8 年分 消費税の手引き（一般用）16〜35 ページの記載例


def test_general_example() -> None:
    found = sheets(GENERAL)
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


def test_simplified_example() -> None:
    found = sheets(SIMPLIFIED)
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


def test_special_example() -> None:
    found = sheets(SPECIAL)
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
    first = sheets(replace(SPECIAL, method=Method.SIMPLIFIED))["SHA020-1"]
    assert (first["G40"], first["G16"], first["G26"]) == (1, 8_321_760, 116_500)
    assert "G39" not in first


# 欄の決まり


def test_refund_and_interim_payment() -> None:
    source = data(
        sale(1_100_000), purchase(3_300_001), interim_national=10_000, interim_local=2_800
    )
    found = sheets(source)
    assert found["SHA010-1"]["G08"] == found["SHA010-1"]["G17"] == 156_000
    # 第二表では、還付の額を負にする
    assert found["SHA010-2"]["G21"] == -156_000
    assert found["SHA010-1"]["G26"] == -(156_000 + 44_000 + 12_800)


@pytest.mark.parametrize("category", range(1, 7))
def test_single_category(category: int) -> None:
    source = data(sale(11_000_000, simplified_category=category), method=Method.SIMPLIFIED)
    found = sheets(source)
    assert found["SHB067-1"]["G13"] == category
    assert "SHB067-2" not in found


def test_two_categories() -> None:
    """第 1 種 50%、第 2 種 30%、第 5 種 20%。高い方の 90% と、残りに 80%。"""
    sales = [
        sale(gross, simplified_category=c)
        for c, gross in ((1, 5_500_000), (2, 3_300_000), (5, 2_200_000))
    ]
    two = sheets(data(*sales, method=Method.SIMPLIFIED))["SHB067-2"]
    assert two["G38"] == two["G55"] == 351_000 + 312_000
    assert two["G03"] == 351_000 + 187_200 + 78_000
    assert "G04" not in two


@pytest.mark.parametrize(
    "source",
    [
        data(sale(1_100_000, date(2027, 1, 1)), year=2027),
        data(sale(1_010_000, date(2027, 4, 1), rate_kind="REDUCED_FOOD"), year=2027),
    ],
)
def test_fields_after_2026_are_not_defined(source: TaxInput) -> None:
    with pytest.raises(fields.FormUnavailableError):
        sheets(source)


def test_rate_without_a_column_is_rejected() -> None:
    tax = closed(data(sale(1_010_000, date(2027, 4, 1), rate_kind="REDUCED_FOOD"), year=2027))
    with pytest.raises(fields.FormUnavailableError):
        fields.sheets(tax, 2026)


# 様式の定義との対応


def _all_lines(categories: tuple[int, ...]) -> list[Any]:
    """どの種類の行もある年分。"""
    found = []
    for kind in ("STANDARD", "REDUCED_FOOD"):
        for i, category in enumerate(categories, start=1):
            found.append(sale(3_300_000 * i, rate_kind=kind, simplified_category=category))
        returned = line(110_000, side="SALE_RETURN", rate_kind=kind)
        found += [
            replace(returned, simplified_category=categories[0]),
            purchase(1_100_000, rate_kind=kind),
            purchase(220_000, rate_kind=kind, invoice_status="TRANSITIONAL", partner_key="a"),
            line(55_000, side="BAD_DEBT", rate_kind=kind),
            line(33_000, side="BAD_DEBT_RECOVERY", rate_kind=kind),
        ]
    return [
        *found,
        sale(500_000, treatment="EXPORT", rate_kind=None),
        sale(10_000, treatment="EXEMPT", rate_kind=None),
    ]


@pytest.mark.parametrize(
    ("method", "uses_special", "categories"),
    [
        (Method.STANDARD, False, (5,)),
        (Method.STANDARD, True, (5,)),
        (Method.SIMPLIFIED, False, (5,)),
        (Method.SIMPLIFIED, True, (5,)),
        (Method.SIMPLIFIED, False, (1, 2)),
        (Method.SIMPLIFIED, False, (1, 2, 3, 4, 5, 6)),
    ],
)
def test_every_value_has_a_field(
    method: Method, uses_special: bool, categories: tuple[int, ...]
) -> None:
    """割り当てた値のうち、様式の定義に欄の無いものが残らないこと。"""
    source = data(
        *_all_lines(categories),
        method=method,
        uses_special=uses_special,
        base_period_sales=9_000_000,
        inventory=(InventoryAdjustment(110_000, "STANDARD", date(2025, 12, 1)),)
        if method is Method.STANDARD and not uses_special
        else (),
        interim_national=10_000,
        interim_local=2_800,
    )
    placed = {c.value for f in load() if f.report == "consumption-tax-return" for c in f.cells()}
    for sheet, cells in sheets(source).items():
        for code in cells:
            assert f"sheets.{sheet}.{code}" in placed


def test_only_filing_knows_the_forms() -> None:
    """様式の ID を、決算の側のコードに書かないこと。"""
    root = Path(__file__).parents[3]
    for folder in ("services/books/src", "packages/closing_contract/src"):
        for path in (root / folder).rglob("*.py"):
            assert not re.search(r"SH[AB]0\d\d", path.read_text(encoding="utf8")), path


def test_forms_are_in_order_and_complete() -> None:
    found = fields.find_forms(["SHB017", "SHB033", "SHA010-2", "SHA010-1"], 2026)
    assert [f.form for f in found] == ["SHA010", "SHB017", "SHB033"]
    # 1 つでも様式が無ければ、作れない
    assert fields.find_forms(["SHA010-1", "SHX999"], 2026) == ()
    assert fields.find_forms([], 2026) == ()
