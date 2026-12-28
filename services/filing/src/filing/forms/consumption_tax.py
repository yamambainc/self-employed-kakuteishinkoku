"""消費税の計算の結果を、令和 8 年分までの申告書と付表の欄に割り当てる。

キーは、帳票の ID とページ。値の無い欄は入れない。
"""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import combinations
from typing import Any, Final

from closing_contract import model as m

from filing.forms.definition import Form, find
from filing.forms.heading import heading
from filing.forms.reports import CONSUMPTION_TAX
from filing.types.etax import ClosingForm
from filing.types.inputs import Inputs

LAST_YEAR: Final = 2026
# 様式に列のある税率。国税の率と、地方消費税を合わせた率
RATES: Final = ((624, 800), (780, 1000))
# 付表 5-3 の、2 種類の事業で 75% 以上の欄の並び
PAIRS: Final = tuple(combinations(range(1, 7), 2))

type Sheet = dict[str, int | str]
type Rate = tuple[int, int]


class FormUnavailableError(ValueError):
    """この年分か税率の欄が、様式に無い。"""


def sheets(tax: m.ConsumptionTax, year: int) -> dict[str, Sheet]:
    """欄の値。1.x の決算は欄の値を持つので、そのまま使う。"""
    result = tax.result
    if result is None:
        return tax.v1_values
    if year > LAST_YEAR:
        raise FormUnavailableError("この年分の様式の欄は、定義されていない")
    if unknown := {_rate(x) for x in result.rates} - set(RATES):
        raise FormUnavailableError(f"様式に無い税率がある: {len(unknown)}")
    is_general = tax.method == "STANDARD"
    found = {
        "SHA010-1" if is_general else "SHA020-1": _first(tax, result, is_general),
        "SHA010-2" if is_general else "SHA020-2": _second(result),
    }
    if result.standard:
        found["SHB017"] = _schedule1(result)
        found["SHB033"] = _schedule2(result, result.standard)
    elif result.simplified:
        found["SHB047"] = _schedule4(result)
        found |= _schedule5(result, result.simplified)
    else:
        found["SHB070"] = _schedule6(result)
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


def _rate(x: m.TaxRate) -> Rate:
    return x.national_rate, x.total_rate


def _three(result: m.ConsumptionTaxResult) -> list[m.RateTotals]:
    """税率 6.24%、税率 7.8%、合計の 3 列。"""
    names = [n for n in m.RateTotals.model_fields if n.endswith("_amount")]
    by_rate = {_rate(x): x for x in result.rates}
    columns = [
        {n: getattr(by_rate[rate], n) if rate in by_rate else 0 for n in names} for rate in RATES
    ]
    columns.append({n: sum(c[n] for c in columns) for n in names})
    return [
        m.RateTotals(national_rate=national, total_rate=total, **c)
        for (national, total), c in zip((*RATES, (0, 0)), columns, strict=True)
    ]


def _by_rate(values: Mapping[Rate, int]) -> tuple[int, int, int]:
    a, b = (values.get(rate, 0) for rate in RATES)
    return a, b, a + b


def _amounts(values: Sequence[m.RateAmount]) -> dict[Rate, int]:
    return {_rate(x): x.amount for x in values}


def _deduction(x: m.RateTotals | m.TaxTotals) -> int:
    """控除税額の小計。"""
    return x.credit_amount + x.returns_amount + x.bad_debt_amount


def _tenths(part: int, whole: int) -> str:
    """百分率を、小数第 2 位以下を切り捨てて書く。返品などが売上を超えた区分では負になる。"""
    if whole <= 0:
        return "0.0"
    tenths = abs(part) * 1000 // whole
    sign = "-" if part < 0 and tenths else ""
    return f"{sign}{tenths // 10}.{tenths % 10}"


def closing_sheets(content: m.ClosingContent) -> dict[str, Sheet]:
    """欄の値。様式の欄が定まっていない年分では空。"""
    try:
        return sheets(content.consumption_tax, content.year)
    except FormUnavailableError:
        return {}


def is_outdated(content: m.ClosingContent) -> bool:
    """様式に対応している年分なのに、決算が計算の結果を持たないか。"""
    return content.consumption_tax.result is None and content.year <= LAST_YEAR


def _form_id(sheet: str) -> str:
    """欄の値の「SHA010-1」のような名前から、帳票の ID を取り出す。"""
    return sheet.split("-", maxsplit=1)[0]


def find_forms(sheets: Iterable[str], year: int) -> tuple[Form, ...]:
    """欄の値を入れる帳票。申告書を先に、付表を後に並べる。足りない帳票があれば空。"""
    wanted = {_form_id(x) for x in sheets}
    found = sorted(
        (f for f in find(CONSUMPTION_TAX, year) if f.form in wanted), key=lambda f: f.form
    )
    return tuple(found) if {f.form for f in found} == wanted else ()


def not_made(content: m.ClosingContent) -> Iterator[tuple[str, str]]:
    """要るが、このツールでは作らない書類の、名前と理由。"""
    sheets = closing_sheets(content)
    if any(sheets.get(name, {}).get("G08") for name in ("SHA010-1", "SHA020-1")):
        yield (
            "消費税の還付申告に関する明細書（個人事業者用）",
            "控除不足還付税額がある。申告書に必ず添える",
        )


def closing_form(tax: m.ConsumptionTax) -> ClosingForm | None:
    """計算の方法で決まる、申告書の種類。特例を使う年分でも変わらない。"""
    if tax.method is None:
        return None
    return "GENERAL" if tax.method == "STANDARD" else "SIMPLIFIED"


def is_refund(tax: m.ConsumptionTax) -> bool:
    return (tax.balance_amount or 0) < 0


def build(content: m.ClosingContent, found: Mapping[str, Sheet], given: Inputs) -> dict[str, Any]:
    """様式の定義が指す値。found は、sheets で割り当てた欄の値。"""
    # 値の無い欄は、割り当てに入っていない
    cells: dict[str, dict[str, int | str | None]] = defaultdict(lambda: defaultdict(lambda: None))
    for name, values in found.items():
        cells[name].update(values)
    return {
        **heading(given, is_refund=is_refund(content.consumption_tax)),
        # 年の途中で課税事業者になった年分でも、個人事業者は暦年を書く
        "period": {"start": date(content.year, 1, 1), "end": date(content.year, 12, 31)},
        "sheets": cells,
    }


def _first(tax: m.ConsumptionTax, result: m.ConsumptionTaxResult, is_general: bool) -> Sheet:
    t = result.totals
    sheet: Sheet = {}
    _put(
        sheet,
        1,
        (
            t.base_amount,
            t.tax_amount,
            t.excess_amount,
            t.credit_amount,
            t.returns_amount,
            t.bad_debt_amount,
            _deduction(t),
            t.national_refund_amount,
            t.national_amount,
            t.interim_national_amount,
            t.national_payable_amount,
            t.interim_national_refund_amount,
        ),
    )
    _put(
        sheet,
        17,
        (
            t.national_refund_amount,
            t.national_amount,
            t.local_refund_amount,
            t.local_amount,
            t.interim_local_amount,
            t.local_payable_amount,
            t.interim_local_refund_amount,
        ),
    )
    sheet["G26"] = tax.balance_amount or 0
    base_sales = tax.base_period_sales_amount or 0
    # 割賦基準、延払基準、工事進行基準、現金主義、課税標準額に対する消費税額の特例は、すべて「無」
    _put(sheet, 29 if is_general else 28, (2, 2, 2, 2, 2))
    if is_general:
        if detail := result.standard:
            _put(sheet, 15, (detail.taxable_sales_amount, detail.total_sales_amount))
        sheet["G27"] = base_sales // 1000
        # 控除税額の計算方法は、全額控除。ほかの方法では、決算が計算を止める
        sheet["G34"] = 3 if result.standard else 8
    else:
        sheet["G16"] = base_sales
        if simplified := result.simplified:
            whole = sum(x.amount for x in simplified.net_sales)
            sheet["G15"] = whole + simplified.export_sales_amount
            for category in _categories(simplified):
                amount = _category_sales(simplified, category)
                # 事業区分の千円の欄だけは、四捨五入で書く
                sheet[f"G{32 + category}"] = (amount + 500) // 1000
                sheet[f"C{category:02d}"] = _tenths(amount, whole)
            sheet["G39"] = 1 if simplified.chosen.categories else 2
        else:
            sheet["G40"] = 1
    return sheet


def _categories(detail: m.SimplifiedTax) -> list[int]:
    return sorted({x.category for x in detail.categories})


def _category_sales(detail: m.SimplifiedTax, category: int) -> int:
    return sum(x.sales_amount for x in detail.categories if x.category == category)


def _second(result: m.ConsumptionTaxResult) -> Sheet:
    a, b, c = _three(result)
    t = result.totals
    local_base = t.national_amount - t.national_refund_amount
    return {
        "G02": c.base_amount,
        "G06": a.consideration_amount,
        "G07": b.consideration_amount,
        "G08": c.consideration_amount,
        "G12": c.tax_amount,
        "G16": a.tax_amount,
        "G17": b.tax_amount,
        "G18": c.returns_amount,
        "G19": c.returns_amount,
        "G21": local_base,
        "G24": local_base,
    }


def _balance_rows(result: m.ConsumptionTaxResult) -> tuple[int, ...]:
    t = result.totals
    return (
        t.national_refund_amount,
        t.national_amount,
        t.national_refund_amount,
        t.national_amount,
        t.local_refund_amount,
        t.local_amount,
    )


def _schedule1(result: m.ConsumptionTaxResult) -> Sheet:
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
            x.base_amount,
            x.consideration_amount,
            x.tax_amount,
            x.excess_credit_amount + x.recovery_amount,
            x.credit_amount,
            x.returns_amount,
            x.returns_amount,
            x.bad_debt_amount,
            _deduction(x),
        )
        for no, value in zip((base, *rest), values, strict=True):
            sheet[f"G{no:02d}"] = value
    _put(sheet, 32, _balance_rows(result))
    return sheet


def _schedule2(result: m.ConsumptionTaxResult, detail: m.StandardTax) -> Sheet:
    """付表 2-3。"""
    sheet: Sheet = {
        "G42": detail.export_sales_amount,
        "G44": detail.taxable_sales_amount,
        "G45": detail.taxable_sales_amount,
        "G46": detail.exempt_sales_amount,
        "G47": detail.total_sales_amount,
        "C01": _tenths(detail.taxable_sales_amount, detail.total_sales_amount),
    }
    purchases = {_rate(p): p for p in detail.purchases}
    rates = {_rate(x): x for x in result.rates}
    rows: tuple[tuple[tuple[int, int, int], Mapping[Rate, int]], ...] = (
        ((1, 20, 41), _amounts(detail.net_sales)),
        ((2, 21, 48), {r: p.gross_amount for r, p in purchases.items()}),
        ((3, 22, 49), {r: p.tax_amount for r, p in purchases.items()}),
        ((4, 23, 50), {r: p.transitional_gross_amount for r, p in purchases.items()}),
        ((5, 24, 51), {r: p.transitional_tax_amount for r, p in purchases.items()}),
        ((7, 28, 55), {r: p.inventory_tax_amount for r, p in purchases.items()}),
        ((8, 29, 56), {r: p.total_tax_amount for r, p in purchases.items()}),
        ((9, 30, 57), {r: p.total_tax_amount for r, p in purchases.items()}),
        ((17, 38, 65), {r: c.credit_amount for r, c in rates.items()}),
        ((18, 39, 66), {r: c.excess_credit_amount for r, c in rates.items()}),
        ((19, 40, 67), {r: c.recovery_amount for r, c in rates.items()}),
    )
    for codes, values in rows:
        for no, value in zip(codes, _by_rate(values), strict=True):
            sheet[f"G{no:02d}"] = value
    return sheet


def _schedule4(result: m.ConsumptionTaxResult) -> Sheet:
    """付表 4-3。"""
    sheet: Sheet = {}
    for first, x in zip((1, 9, 17), _three(result), strict=True):
        _put(
            sheet,
            first,
            (
                x.base_amount,
                x.consideration_amount,
                x.tax_amount,
                x.recovery_amount,
                x.credit_amount,
                x.returns_amount,
                x.bad_debt_amount,
                _deduction(x),
            ),
        )
    _put(sheet, 25, _balance_rows(result))
    return sheet


def _schedule5(result: m.ConsumptionTaxResult, detail: m.SimplifiedTax) -> dict[str, Sheet]:
    """付表 5-3。"""
    one: Sheet = {}
    for first, column in zip((1, 5, 9), _three(result), strict=True):
        _put(
            one,
            first,
            (
                column.tax_amount,
                column.recovery_amount,
                column.returns_amount,
                column.credit_basis_amount,
            ),
        )
    chosen = _by_rate(_amounts(detail.chosen.credits))
    categories = _categories(detail)
    if len(categories) <= 1:
        one["G13"] = categories[0] if categories else 0
        _put(one, 14, chosen)
        return {"SHB067-1": one}

    net_sales = _by_rate(_amounts(detail.net_sales))
    whole = net_sales[2]
    for no, value in zip((17, 24, 31), net_sales, strict=True):
        one[f"G{no}"] = value
    tax_totals = dict.fromkeys(RATES, 0)
    for x in detail.categories:
        tax_totals[_rate(x)] += x.tax_amount
    for no, value in zip((38, 45, 52), _by_rate(tax_totals), strict=True):
        one[f"G{no}"] = value
    for category in categories:
        rows = {_rate(x): x for x in detail.categories if x.category == category}
        for codes, source in (
            ((17, 24, 31), {r: x.sales_amount for r, x in rows.items()}),
            ((38, 45, 52), {r: x.tax_amount for r, x in rows.items()}),
        ):
            for first, value in zip(codes, _by_rate(source), strict=True):
                one[f"G{first + category}"] = value
        one[f"C{category:02d}"] = _tenths(_category_sales(detail, category), whole)

    two: Sheet = {}
    major = [f for f in detail.formulas if len(f.categories) == 1]
    for formula in detail.formulas:
        credits = _by_rate(_amounts(formula.credits))
        if not formula.categories:
            _put(two, 1, credits)
        elif len(formula.categories) == 2:
            no = PAIRS.index((formula.categories[0], formula.categories[1]))
            for first, value in zip((8, 23, 38), credits, strict=True):
                two[f"G{first + no:02d}"] = value
    if major:
        two["G04"] = major[0].categories[0]
        _put(two, 5, _by_rate(_amounts(major[0].credits)))
    _put(two, 53, chosen)
    return {"SHB067-1": one, "SHB067-2": two}


def _schedule6(result: m.ConsumptionTaxResult) -> Sheet:
    """付表 6。"""
    sheet: Sheet = {}
    for first, x in zip((1, 9, 17), _three(result), strict=True):
        _put(
            sheet,
            first,
            (
                x.consideration_amount,
                x.base_amount,
                x.tax_amount,
                x.recovery_amount,
                x.returns_amount,
                x.credit_basis_amount,
                x.credit_amount,
                x.bad_debt_amount,
            ),
        )
    return sheet
