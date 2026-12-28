"""締めた決算と、今の計算の、申告に渡す消費税の値の違い。"""

from collections.abc import Iterator
from typing import Final

from closing_contract import model as m

from books.types.closing import ConsumptionTaxDifference, ConsumptionTaxItem
from books.usecase import closing_content
from books.usecase.context import Context
from books.usecase.years import get_year

type Value = int | str

UNKNOWN: Final = "分からない"

# 画面に出す名前。項目が増えて名前が無ければ、テストが失敗する
LABELS: Final[dict[tuple[type[m.Part], str], str]] = {
    (m.ConsumptionTax, "base_period_sales_amount"): "基準期間の課税売上高",
    (m.ConsumptionTax, "interim_national_amount"): "設定の中間納付（国税）",
    (m.ConsumptionTax, "interim_local_amount"): "設定の中間納付（地方消費税）",
    (m.ConsumptionTax, "method"): "計算の方法",
    (m.ConsumptionTax, "special_code"): "特例",
    (m.ConsumptionTax, "annual_amount"): "1 年分の税額",
    (m.ConsumptionTax, "balance_amount"): "中間納付を引いた後の税額",
    (m.RateTotals, "consideration_amount"): "課税資産の譲渡等の対価の額",
    (m.RateTotals, "base_amount"): "課税標準額",
    (m.RateTotals, "tax_amount"): "課税標準額に対する消費税額",
    (m.RateTotals, "credit_amount"): "控除対象仕入税額",
    (m.RateTotals, "excess_credit_amount"): "控除過大調整税額",
    (m.RateTotals, "returns_amount"): "返還等対価に係る税額",
    (m.RateTotals, "bad_debt_amount"): "貸倒れに係る税額",
    (m.RateTotals, "recovery_amount"): "貸倒回収に係る消費税額",
    (m.RateTotals, "credit_basis_amount"): "控除の基礎となる消費税額",
    (m.TaxTotals, "base_amount"): "課税標準額",
    (m.TaxTotals, "tax_amount"): "課税標準額に対する消費税額",
    (m.TaxTotals, "excess_amount"): "控除過大調整税額",
    (m.TaxTotals, "credit_amount"): "控除対象仕入税額",
    (m.TaxTotals, "returns_amount"): "返還等対価に係る税額",
    (m.TaxTotals, "bad_debt_amount"): "貸倒れに係る税額",
    (m.TaxTotals, "national_amount"): "差引税額",
    (m.TaxTotals, "national_refund_amount"): "控除不足還付税額",
    (m.TaxTotals, "local_amount"): "地方消費税の納税額",
    (m.TaxTotals, "local_refund_amount"): "地方消費税の還付額",
    (m.TaxTotals, "interim_national_amount"): "中間納付税額",
    (m.TaxTotals, "interim_local_amount"): "中間納付譲渡割額",
    (m.TaxTotals, "national_payable_amount"): "納付税額",
    (m.TaxTotals, "interim_national_refund_amount"): "中間納付還付税額",
    (m.TaxTotals, "local_payable_amount"): "納付譲渡割額",
    (m.TaxTotals, "interim_local_refund_amount"): "中間納付還付譲渡割額",
    (m.StandardTax, "net_sales"): "課税売上額",
    (m.StandardTax, "export_sales_amount"): "免税売上額",
    (m.StandardTax, "exempt_sales_amount"): "非課税売上額",
    (m.StandardTax, "taxable_sales_amount"): "課税資産の譲渡等の対価の合計",
    (m.StandardTax, "total_sales_amount"): "資産の譲渡等の対価の合計",
    (m.PurchaseTotals, "gross_amount"): "課税仕入れの額",
    (m.PurchaseTotals, "tax_amount"): "課税仕入れに係る消費税額",
    (m.PurchaseTotals, "transitional_gross_amount"): "経過措置の課税仕入れの額",
    (m.PurchaseTotals, "transitional_tax_amount"): "経過措置の課税仕入れに係る消費税額",
    (m.PurchaseTotals, "inventory_tax_amount"): "棚卸資産の調整の税額",
    (m.PurchaseTotals, "total_tax_amount"): "課税仕入れ等の税額の合計",
    (m.SimplifiedTax, "net_sales"): "課税売上高",
    (m.SimplifiedTax, "export_sales_amount"): "免税売上額",
    (m.CategorySales, "sales_amount"): "事業区分の課税売上高",
    (m.CategorySales, "tax_amount"): "事業区分の消費税額",
    (m.DeemedCredit, "categories"): "使った計算式",
    (m.DeemedCredit, "credits"): "控除対象仕入税額",
}
# 申告書に書かない、状態と説明。1.x の決算の値は、今の計算の結果と形が違うので比べない
_IGNORED: Final = {"status", "reason", "liability_checked", "v1_values"}


def find(ctx: Context, content: m.ClosingContent) -> ConsumptionTaxDifference | None:
    """申告に渡す値を、まとめて比べる。違いが無いか、どちらかの額が無ければ None。"""
    closed = content.consumption_tax
    current = closing_content.consumption_tax_item(ctx, get_year(ctx, content.year))[0]
    if closed.annual_amount is None or current.annual_amount is None:
        return None
    if closed.result is None:
        current = current.model_copy(update={"result": None})
    # 選んだ計算式の控除は、税率ごとの控除と同じ名前で出す。どちらの違いも見つけ、1 行にまとめる
    found: dict[tuple[str, Value, Value], None] = {}
    for values in (_values, _chosen):
        before, after = dict(values(closed)), dict(values(current))
        for name in {**before, **after}:
            # 0 円の区分や税率の行は、あっても無くても同じとみなす
            old, new = before.get(name, 0), after.get(name, 0)
            # 今は分からないだけの値は、違いとみなさない。締め直すと、分かっていた値が消える
            if new is not None and old != new:
                found[name, UNKNOWN if old is None else old, new] = None
    items = [ConsumptionTaxItem(name=n, closed=b, current=a) for n, b, a in found]
    if not items:
        return None
    return ConsumptionTaxDifference(
        closed_annual_amount=closed.annual_amount,
        current_annual_amount=current.annual_amount,
        items=items,
    )


def _values(tax: m.ConsumptionTax) -> Iterator[tuple[str, Value | None]]:
    """画面に出す名前と値。None は、額が分からないか、設定が無いこと。0 とは区別する。"""
    for field in type(tax).model_fields:
        value = getattr(tax, field)
        if field not in _IGNORED and field != "result":
            yield LABELS[type(tax), field], value
    if result := tax.result:
        for rate in result.rates:
            yield from _amounts(rate, _rate(rate))
        yield from _amounts(result.totals, "合計")
        if standard := result.standard:
            yield from _amounts(standard)
            for purchase in standard.purchases:
                yield from _amounts(purchase, _rate(purchase))
        if simplified := result.simplified:
            yield from _amounts(simplified)
            for x in simplified.categories:
                yield from _amounts(x, f"第 {x.category} 種、{_rate(x)}")
            for formula in simplified.formulas:
                yield from _credits(formula, f"{_formula(formula)}、")


def _chosen(tax: m.ConsumptionTax) -> Iterator[tuple[str, Value | None]]:
    if tax.result and (simplified := tax.result.simplified):
        yield from _credits(simplified.chosen)
        yield LABELS[m.DeemedCredit, "categories"], _formula(simplified.chosen)


def _amounts(part: m.Part, where: str = "") -> Iterator[tuple[str, int]]:
    """part の金額。税率ごとの一覧も含む。"""
    for field in type(part).model_fields:
        value = getattr(part, field)
        if field.endswith("_amount"):
            yield LABELS[type(part), field] + (f"（{where}）" if where else ""), value
        elif field == "net_sales":
            for x in value:
                yield f"{LABELS[type(part), field]}（{_rate(x)}）", x.amount


def _credits(formula: m.DeemedCredit, where: str = "") -> Iterator[tuple[str, int]]:
    for x in formula.credits:
        yield f"{LABELS[type(formula), 'credits']}（{where}{_rate(x)}）", x.amount


def _rate(x: m.TaxRate) -> str:
    return f"{x.total_rate / 100:g}%"


def _formula(x: m.DeemedCredit) -> str:
    if not x.categories:
        return "原則の計算"
    return "と".join(f"第 {c} 種" for c in x.categories) + "が 75% 以上の計算"
