"""画面に示す、消費税の計算と方法の比較。"""

from arithmetic import Step
from closing_contract import simplified_tax_notices
from service_platform.tax_rules import RuleUse

from books.domain import consumption_tax as tax
from books.types.consumption_tax import (
    ConsumptionTax,
    MethodChoice,
    TaxStep,
    TaxTotals,
)
from books.types.years import FiscalYear
from books.usecase.consumption_tax import STOP_REASONS, calculate, tax_input
from books.usecase.consumption_tax_result import to_contract
from books.usecase.consumption_tax_settlement import interim_paid
from books.usecase.context import Context
from books.usecase.tax_liability import PastSales, judge, liability_input
from books.usecase.years import get_year


def report(ctx: Context, year: int) -> ConsumptionTax:
    fiscal_year = get_year(ctx, year)
    outcome = calculate(ctx, fiscal_year)
    judged = judge(ctx, fiscal_year)
    result = outcome.result if outcome else None
    return ConsumptionTax(
        year=year,
        status="EXEMPT" if outcome is None else "CALCULATED" if result else "NOT_CALCULATED",
        reasons=[*outcome.errors, *outcome.stopped] if outcome else [],
        is_stopped=bool(outcome and outcome.stopped),
        totals=_totals(result) if result else None,
        steps=[_step(s) for s in result.steps] if result else [],
        choices=_choices(ctx, fiscal_year, judged.past) if result else [],
        base_period_sales_amount=judged.past.base,
        specified_period_sales_amount=judged.past.specified,
        is_taxable=judged.is_taxable,
        findings=list(judged.findings),
        notices=simplified_tax_notices(to_contract(result)) if result else [],
        interim_paid_amount=interim_paid(ctx, fiscal_year) if outcome else 0,
    )


def _totals(result: tax.TaxResult) -> TaxTotals:
    t = result.totals
    return TaxTotals(
        base_amount=t.base,
        output_tax_amount=t.tax + t.excess,
        deduction_amount=t.deduction,
        national_amount=t.national - t.national_refund,
        local_amount=t.local - t.local_refund,
        annual_amount=t.annual,
        interim_amount=t.interim_national + t.interim_local,
        balance_amount=t.balance,
    )


def _step(step: Step) -> TaxStep:
    return TaxStep(
        formula=step.formula,
        inputs=dict(step.inputs),
        result=step.result,
        rules=[RuleUse.of(r) for r in step.rules],
    )


def _choices(ctx: Context, year: FiscalYear, past: PastSales) -> list[MethodChoice]:
    s = year.settings
    is_simplified = s.consumption_tax_method == "SIMPLIFIED"
    found = tax.compare(
        tax_input(ctx, year, past),
        liability_input(year, past),
        ctx.rules,
        # 簡易課税を選んでいる年分は、届出の効力がある
        has_simplified_notice=is_simplified,
    )
    items = []
    for x in found:
        reasons = [STOP_REASONS[r] for r in x.stopped]
        if x.available is False and x.method is tax.Method.SIMPLIFIED and not x.uses_special:
            reasons.append("前の年までに、簡易課税制度選択届出書を出す必要があります")
        if x.available is False and x.method is tax.Method.STANDARD and not x.uses_special:
            reasons.append("簡易課税の届出の効力がある間は選べません")
        items.append(
            MethodChoice(
                method=x.method.value,
                is_special=x.uses_special,
                is_available=x.available,
                annual_amount=x.annual,
                reasons=reasons,
                is_current=x.uses_special == (s.consumption_tax_special_code is not None)
                and x.method.value == s.consumption_tax_method,
            )
        )
    return items
