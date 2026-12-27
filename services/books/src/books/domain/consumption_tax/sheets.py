"""令和 8 年分までの申告書と付表の、項目コードごとの値。

キーは、帳票の ID とページ。値の無い欄は入れない。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from itertools import combinations

from books.domain.consumption_tax.model import (
    ConsumptionTaxInputError,
    Method,
    Rate,
    RateColumn,
    SimplifiedDetail,
    SpecialDetail,
    StandardDetail,
    TaxResult,
)

LAST_YEAR = 2026
REDUCED, STANDARD = Rate(624, 800), Rate(780, 1000)
RATES = (REDUCED, STANDARD)
EMPTY = RateColumn(0, 0, 0, 0, 0, 0, 0)
PAIRS = tuple(combinations(range(1, 7), 2))
"""付表 5-3 の、2 種類の事業で 75% 以上の欄の並び。"""

type Sheet = dict[str, int | str]


def sheets(result: TaxResult) -> dict[str, Sheet]:
    if result.year > LAST_YEAR:
        raise ConsumptionTaxInputError("year", "この年分の様式の欄は、定義されていない")
    if unknown := set(result.columns) - set(RATES):
        raise ConsumptionTaxInputError("rate", f"様式に無い税率がある: {len(unknown)}")
    detail = result.detail
    is_general = result.method is Method.STANDARD
    found = {
        "SHA010-1" if is_general else "SHA020-1": _first(result, is_general),
        "SHA010-2" if is_general else "SHA020-2": _second(result),
    }
    if isinstance(detail, SpecialDetail):
        found["SHB070"] = _schedule6(result)
    elif isinstance(detail, StandardDetail):
        found["SHB017"] = _schedule1(result)
        found["SHB033"] = _schedule2(result, detail)
    else:
        found["SHB047"] = _schedule4(result)
        found |= _schedule5(result, detail)
    return {name: _drop_empty(sheet, _TOTALS.get(name, ())) for name, sheet in found.items()}


_FIRST_TOTALS = ("G01", "G02", "G07", "G09", "G11", "G18", "G20", "G22", "G26")
_TOTALS = {"SHA010-1": _FIRST_TOTALS, "SHA020-1": _FIRST_TOTALS}
"""0 円でも書く、合計の欄。"""


def _drop_empty(sheet: Sheet, totals: Iterable[str]) -> Sheet:
    keep = set(totals)
    return {code: value for code, value in sheet.items() if value != 0 or code in keep}


def _put(sheet: Sheet, first: int, values: Iterable[int]) -> None:
    """連続する項目コードに、順に入れる。"""
    for no, value in enumerate(values, first):
        sheet[f"G{no:02d}"] = value


def _three(result: TaxResult) -> list[RateColumn]:
    """税率 6.24%、税率 7.8%、合計の 3 列。"""
    a, b = (result.columns.get(rate, EMPTY) for rate in RATES)
    names = RateColumn.__dataclass_fields__
    return [a, b, RateColumn(**{n: getattr(a, n) + getattr(b, n) for n in names})]


def _by_rate(values: Mapping[Rate, int]) -> tuple[int, int, int]:
    a, b = (values.get(rate, 0) for rate in RATES)
    return a, b, a + b


def _tenths(part: int, whole: int) -> str:
    """百分率を、小数第 2 位以下を切り捨てて書く。"""
    if whole <= 0:
        return "0.0"
    tenths = part * 1000 // whole
    return f"{tenths // 10}.{tenths % 10}"


def _first(result: TaxResult, is_general: bool) -> Sheet:
    t, detail = result.totals, result.detail
    sheet: Sheet = {}
    _put(
        sheet,
        1,
        (
            t.base,
            t.tax,
            t.excess,
            t.credit,
            t.returns,
            t.bad_debt,
            t.deduction,
            t.national_refund,
            t.national,
            t.interim_national,
            t.national_payable,
            t.interim_national_refund,
        ),
    )
    _put(
        sheet,
        17,
        (
            t.national_refund,
            t.national,
            t.local_refund,
            t.local,
            t.interim_local,
            t.local_payable,
            t.interim_local_refund,
        ),
    )
    sheet["G26"] = t.balance
    base_sales = result.base_period_sales or 0
    # 割賦基準、延払基準、工事進行基準、現金主義、課税標準額に対する消費税額の特例は、すべて「無」
    _put(sheet, 29 if is_general else 28, (2, 2, 2, 2, 2))
    if is_general:
        if isinstance(detail, StandardDetail):
            _put(sheet, 15, (detail.taxable_sales, detail.total_sales))
        sheet["G27"] = base_sales // 1000
        sheet["G34"] = 8 if isinstance(detail, SpecialDetail) else 3
    else:
        sheet["G16"] = base_sales
        if isinstance(detail, SimplifiedDetail):
            sheet["G15"] = sum(detail.net_sales.values()) + detail.export_sales
            whole = sum(detail.net_sales.values())
            for category in detail.categories:
                amount = _category_total(detail.sales_by_category, category)
                # 事業区分の千円の欄だけは、四捨五入で書く
                sheet[f"G{32 + category}"] = (amount + 500) // 1000
                sheet[f"C{category:02d}"] = _tenths(amount, whole)
            sheet["G39"] = 1 if detail.chosen.categories else 2
        else:
            sheet["G40"] = 1
    return sheet


def _category_total(values: Mapping[tuple[Rate, int], int], category: int) -> int:
    return sum(amount for (_, c), amount in values.items() if c == category)


def _second(result: TaxResult) -> Sheet:
    a, b, c = _three(result)
    t = result.totals
    local_base = t.national - t.national_refund
    return {
        "G02": c.base,
        "G06": a.consideration,
        "G07": b.consideration,
        "G08": c.consideration,
        "G12": c.tax,
        "G16": a.tax,
        "G17": b.tax,
        "G18": c.returns,
        "G19": c.returns,
        "G21": local_base,
        "G24": local_base,
    }


def _balance_rows(result: TaxResult) -> tuple[int, ...]:
    t = result.totals
    return (
        t.national_refund,
        t.national,
        t.national_refund,
        t.national,
        t.local_refund,
        t.local,
    )


def _schedule1(result: TaxResult) -> Sheet:
    """付表 1-3。"""
    sheet: Sheet = {}
    for (base, *rest), x in zip(
        (
            (1, 2, 3, 4, 5, 6, 7, 8, 9),
            (10, 11, 13, 14, 15, 16, 17, 19, 20),
            (21, 22, 24, 25, 26, 27, 28, 30, 31),
        ),
        _three(result),
        strict=True,
    ):
        values = (
            x.base,
            x.consideration,
            x.tax,
            x.excess + x.recovery,
            x.credit,
            x.returns,
            x.returns,
            x.bad_debt,
            x.deduction,
        )
        for no, value in zip((base, *rest), values, strict=True):
            sheet[f"G{no:02d}"] = value
    _put(sheet, 32, _balance_rows(result))
    return sheet


def _schedule2(result: TaxResult, detail: StandardDetail) -> Sheet:
    """付表 2-3。"""
    sheet: Sheet = {
        "G42": detail.export_sales,
        "G44": detail.taxable_sales,
        "G45": detail.taxable_sales,
        "G46": detail.exempt_sales,
        "G47": detail.total_sales,
        "C01": _tenths(detail.taxable_sales, detail.total_sales),
    }
    purchases = detail.purchases
    rows: tuple[tuple[tuple[int, int, int], Mapping[Rate, int]], ...] = (
        ((1, 20, 41), detail.net_sales),
        ((2, 21, 48), {r: p.gross for r, p in purchases.items()}),
        ((3, 22, 49), {r: p.tax for r, p in purchases.items()}),
        ((4, 23, 50), {r: p.transitional_gross for r, p in purchases.items()}),
        ((5, 24, 51), {r: p.transitional_tax for r, p in purchases.items()}),
        ((7, 28, 55), {r: p.inventory_tax for r, p in purchases.items()}),
        ((8, 29, 56), {r: p.total for r, p in purchases.items()}),
        ((9, 30, 57), {r: p.total for r, p in purchases.items()}),
        ((17, 38, 65), {r: c.credit for r, c in result.columns.items()}),
        ((18, 39, 66), {r: c.excess for r, c in result.columns.items()}),
        ((19, 40, 67), {r: c.recovery for r, c in result.columns.items()}),
    )
    for codes, values in rows:
        for no, value in zip(codes, _by_rate(values), strict=True):
            sheet[f"G{no:02d}"] = value
    return sheet


def _schedule4(result: TaxResult) -> Sheet:
    """付表 4-3。"""
    sheet: Sheet = {}
    for first, x in zip((1, 9, 17), _three(result), strict=True):
        _put(
            sheet,
            first,
            (
                x.base,
                x.consideration,
                x.tax,
                x.recovery,
                x.credit,
                x.returns,
                x.bad_debt,
                x.deduction,
            ),
        )
    _put(sheet, 25, _balance_rows(result))
    return sheet


def _schedule5(result: TaxResult, detail: SimplifiedDetail) -> dict[str, Sheet]:
    """付表 5-3。"""
    one: Sheet = {}
    columns = _three(result)
    basis = sum(x.basis for x in columns[:2])
    for first, x in zip((1, 5, 9), columns, strict=True):
        _put(one, first, (x.tax, x.recovery, x.returns, basis if first == 9 else x.basis))
    chosen = _by_rate(detail.chosen.credits)
    if len(detail.categories) <= 1:
        one["G13"] = detail.categories[0] if detail.categories else 0
        _put(one, 14, chosen)
        return {"SHB067-1": one}

    whole = sum(detail.net_sales.values())
    for no, value in zip((17, 24, 31), _by_rate(detail.net_sales), strict=True):
        one[f"G{no}"] = value
    tax_totals = dict.fromkeys(RATES, 0)
    for (rate, _), tax in detail.tax_by_category.items():
        tax_totals[rate] += tax
    for no, value in zip((38, 45, 52), _by_rate(tax_totals), strict=True):
        one[f"G{no}"] = value
    for category in detail.categories:
        for (a, b, c), source in (
            ((17, 24, 31), detail.sales_by_category),
            ((38, 45, 52), detail.tax_by_category),
        ):
            own = _by_rate({r: v for (r, k), v in source.items() if k == category})
            for first, value in zip((a, b, c), own, strict=True):
                one[f"G{first + category}"] = value
        amount = _category_total(detail.sales_by_category, category)
        one[f"C{category:02d}"] = _tenths(amount, whole)

    two: Sheet = {}
    major = [f for f in detail.formulas if len(f.categories) == 1]
    for formula in detail.formulas:
        credits = _by_rate(formula.credits)
        if not formula.categories:
            _put(two, 1, credits)
        elif len(formula.categories) == 2:
            no = PAIRS.index((formula.categories[0], formula.categories[1]))
            for first, value in zip((8, 23, 38), credits, strict=True):
                two[f"G{first + no:02d}"] = value
    if major:
        two["G04"] = major[0].categories[0]
        _put(two, 5, _by_rate(major[0].credits))
    _put(two, 53, chosen)
    return {"SHB067-1": one, "SHB067-2": two}


def _schedule6(result: TaxResult) -> Sheet:
    """付表 6。"""
    sheet: Sheet = {}
    columns = _three(result)
    basis = sum(x.basis for x in columns[:2])
    for first, x in zip((1, 9, 17), columns, strict=True):
        _put(
            sheet,
            first,
            (
                x.consideration,
                x.base,
                x.tax,
                x.recovery,
                x.returns,
                basis if first == 17 else x.basis,
                x.credit,
                x.bad_debt,
            ),
        )
    return sheet
