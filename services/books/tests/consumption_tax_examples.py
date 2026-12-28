"""消費税の計算の入力。books の計算と、filing の申告書の欄のテストで使う。"""

import random
from datetime import date
from typing import Any

from books.domain.consumption_tax import (
    InventoryAdjustment,
    Method,
    Rate,
    TaxInput,
    TaxLine,
    TaxResult,
    calculate,
)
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


# 国税庁 令和 8 年分 消費税の手引き（簡易課税用）16〜37 ページの記載例

SIMPLIFIED = data(
    sale(10_240_000, rate_kind="REDUCED_FOOD", simplified_category=2),
    sale(7_680_000, simplified_category=2),
    sale(280_000, simplified_category=4),
    method=Method.SIMPLIFIED,
    base_period_sales=14_951_456,
)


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


# 記載例に無い組み合わせ


def varied(number: int) -> TaxInput:
    """どの種類の行もありうる年分。同じ番号なら、いつも同じ。"""
    r = random.Random(number)  # noqa: S311
    kinds: list[Any] = ["STANDARD", "REDUCED_FOOD", "REDUCED_NEWSPAPER"][: r.randint(1, 3)]
    method = r.choice(list(Method))
    uses_special = r.random() < 0.3
    categories = r.sample(range(1, 7), r.randint(1, 6))
    lines = [
        sale(r.randint(1, 9_000_000), rate_kind=r.choice(kinds), simplified_category=c)
        for c in categories
    ]
    # 0 円の欄と負の額も出るように、どの種類の行も、あったり無かったりする
    for side, most in (
        ("SALE_RETURN", 200_000),
        ("PURCHASE", 5_000_000),
        ("PURCHASE_RETURN", 900_000),
        ("BAD_DEBT", 90_000),
        ("BAD_DEBT_RECOVERY", 90_000),
    ):
        for kind in kinds:
            if r.random() < 0.5:
                more: dict[str, Any] = {}
                if side == "PURCHASE" and r.random() < 0.3:
                    more = {"invoice_status": "TRANSITIONAL", "partner_key": "a"}
                if side == "SALE_RETURN":
                    more = {"simplified_category": r.choice(categories)}
                lines.append(line(r.randint(1, most), side=side, rate_kind=kind, **more))
    if r.random() < 0.4:
        lines.append(sale(r.randint(1, 900_000), treatment="EXPORT", rate_kind=None))
    if r.random() < 0.4:
        lines.append(sale(r.randint(1, 30_000), treatment="EXEMPT", rate_kind=None))
    is_paid = r.random() < 0.5
    has_stock = method is Method.STANDARD and not uses_special and r.random() < 0.4
    return data(
        *lines,
        method=method,
        uses_special=uses_special,
        base_period_sales=r.choice([None, 0, 999, r.randint(1_000, 50_000_000)]),
        inventory=(InventoryAdjustment(r.randint(1, 900_000), "STANDARD", date(2025, 12, 1)),)
        if has_stock
        else (),
        interim_national=r.randint(1, 500_000) if is_paid else 0,
        interim_local=r.randint(1, 140_000) if is_paid else 0,
    )


def pair(first: int, second: int) -> TaxInput:
    """2 種類の事業で、売上の 75% 以上になる年分。"""
    third = next(c for c in range(1, 7) if c not in (first, second))
    amounts = ((first, 4_400_001), (second, 3_300_001), (third, 1_100_001))
    lines = [sale(amount, simplified_category=c) for c, amount in amounts]
    food = [sale(c * 100_003, rate_kind="REDUCED_FOOD", simplified_category=c) for c, _ in amounts]
    return data(*lines, *food, method=Method.SIMPLIFIED)
