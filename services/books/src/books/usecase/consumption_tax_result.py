"""消費税の計算の結果を、決算スナップショットの形にする。"""

from collections.abc import Mapping

from closing_contract import model as m

from books.domain import consumption_tax as tax


def to_contract(result: tax.TaxResult) -> m.ConsumptionTaxResult:
    detail = result.detail
    return m.ConsumptionTaxResult(
        rates=[
            m.RateTotals(
                national_rate=rate.national,
                total_rate=rate.total,
                consideration_amount=x.consideration,
                base_amount=x.base,
                tax_amount=x.tax,
                credit_amount=x.credit,
                excess_credit_amount=x.excess,
                returns_amount=x.returns,
                bad_debt_amount=x.bad_debt,
                recovery_amount=x.recovery,
                credit_basis_amount=x.basis,
            )
            for rate, x in sorted(result.columns.items())
        ],
        totals=_totals(result.totals),
        standard=_standard(detail) if isinstance(detail, tax.StandardDetail) else None,
        simplified=_simplified(detail) if isinstance(detail, tax.SimplifiedDetail) else None,
    )


def _totals(t: tax.Totals) -> m.TaxTotals:
    return m.TaxTotals(
        base_amount=t.base,
        tax_amount=t.tax,
        excess_amount=t.excess,
        credit_amount=t.credit,
        returns_amount=t.returns,
        bad_debt_amount=t.bad_debt,
        national_amount=t.national,
        national_refund_amount=t.national_refund,
        local_amount=t.local,
        local_refund_amount=t.local_refund,
        interim_national_amount=t.interim_national,
        interim_local_amount=t.interim_local,
        national_payable_amount=t.national_payable,
        interim_national_refund_amount=t.interim_national_refund,
        local_payable_amount=t.local_payable,
        interim_local_refund_amount=t.interim_local_refund,
    )


def _amounts(values: Mapping[tax.Rate, int]) -> list[m.RateAmount]:
    return [
        m.RateAmount(national_rate=rate.national, total_rate=rate.total, amount=amount)
        for rate, amount in sorted(values.items())
    ]


def _standard(detail: tax.StandardDetail) -> m.StandardTax:
    return m.StandardTax(
        net_sales=_amounts(detail.net_sales),
        export_sales_amount=detail.export_sales,
        exempt_sales_amount=detail.exempt_sales,
        taxable_sales_amount=detail.taxable_sales,
        total_sales_amount=detail.total_sales,
        purchases=[
            m.PurchaseTotals(
                national_rate=rate.national,
                total_rate=rate.total,
                gross_amount=p.gross,
                tax_amount=p.tax,
                transitional_gross_amount=p.transitional_gross,
                transitional_tax_amount=p.transitional_tax,
                inventory_tax_amount=p.inventory_tax,
                total_tax_amount=p.total,
            )
            for rate, p in sorted(detail.purchases.items())
        ],
    )


def _simplified(detail: tax.SimplifiedDetail) -> m.SimplifiedTax:
    formulas = [
        m.DeemedCredit(categories=list(f.categories), credits=_amounts(f.credits))
        for f in detail.formulas
    ]
    return m.SimplifiedTax(
        net_sales=_amounts(detail.net_sales),
        export_sales_amount=detail.export_sales,
        categories=[
            m.CategorySales(
                national_rate=rate.national,
                total_rate=rate.total,
                category=category,
                sales_amount=amount,
                tax_amount=detail.tax_by_category[rate, category],
            )
            for (rate, category), amount in sorted(detail.sales_by_category.items())
        ],
        formulas=formulas,
        chosen=formulas[detail.formulas.index(detail.chosen)],
    )
