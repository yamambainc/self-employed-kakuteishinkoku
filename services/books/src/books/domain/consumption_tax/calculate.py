"""1 つの年分の納付税額。順序は docs/tax/consumption-tax/calculation.md に従う。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from taxrules import RuleSet, TaxYear, codes

from books.domain.consumption_tax.credits import (
    has_full_credit,
    label,
    simplified_detail,
    special_credit,
    standard_detail,
)
from books.domain.consumption_tax.liability import special_code
from books.domain.consumption_tax.lines import Group, Totaled, select, total
from books.domain.consumption_tax.model import (
    Answer,
    ConsumptionTaxInputError,
    Method,
    Rate,
    RateColumn,
    Rules,
    SimplifiedDetail,
    SpecialDetail,
    StandardDetail,
    Stopped,
    StopReason,
    TaxInput,
    TaxResult,
    Totals,
    Trace,
)


def calculate(data: TaxInput, rules: Rules) -> TaxResult | Stopped:
    """計算の結果か、止めた理由を返す。"""
    _check(data)
    if data.other_taxable_sales is not Answer.NONE:
        return Stopped((StopReason.OTHER_TAXABLE_SALES,))
    totaled = total(data, select(data), rules)
    trace = Trace()
    year = TaxYear(data.year)
    rounding = rules.find(codes.CONSUMPTION_TAX_AMOUNT_ROUNDING, year)
    base_rounding = rules.find(codes.CONSUMPTION_TAX_BASE_ROUNDING, year)
    columns = {
        rate: _sales_column(rate, group, rounding, base_rounding, trace)
        for rate, group in totaled.groups.items()
    }
    detail: StandardDetail | SimplifiedDetail | SpecialDetail
    if data.uses_special:
        code = special_code(data.year, rules)
        if code is None:
            raise ConsumptionTaxInputError("consumption_tax_special_code", "特例の無い年分である")
        detail = SpecialDetail(code)
        credits = {
            rate: special_credit(totaled.groups[rate], column, rate, data.year, rules, trace)
            for rate, column in columns.items()
        }
    elif data.method is Method.SIMPLIFIED:
        detail = simplified_detail(totaled, columns, data.year, rules, rounding, trace)
        credits = dict(detail.chosen.credits)
    else:
        detail = standard_detail(totaled, rounding, trace)
        if reasons := _standard_stops(data, totaled, detail, rules):
            return Stopped(reasons)
        credits = {rate: p.total for rate, p in detail.purchases.items()}
    columns = {rate: _with_credit(column, credits[rate]) for rate, column in columns.items()}
    return TaxResult(
        year=data.year,
        method=data.method,
        columns=columns,
        totals=_settle(data, columns, rules, trace),
        detail=detail,
        base_period_sales=data.base_period_sales,
        steps=trace.steps,
    )


def _check(data: TaxInput) -> None:
    if data.taxable_from.year != data.year:
        raise ConsumptionTaxInputError("taxable_from", "課税期間の開始日が、その年の日でない")
    if data.interim_national < 0 or data.interim_local < 0:
        raise ConsumptionTaxInputError("interim", "中間納付の額は 0 以上にする")


def _standard_stops(
    data: TaxInput, totaled: Totaled, detail: StandardDetail, rules: Rules
) -> tuple[StopReason, ...]:
    reasons = []
    months = 13 - data.taxable_from.month
    # 控除する仕入れが無ければ、全額を控除できるかどうかは税額に影響しない
    if any(p.total for p in detail.purchases.values()) and not has_full_credit(
        detail, data.year, months, rules
    ):
        reasons.append(StopReason.PARTIAL_INPUT_CREDIT)
    limit = rules.find(codes.TRANSITIONAL_CREDIT_PARTNER_LIMIT, TaxYear(data.year)).amount()
    if any(amount > limit for amount in totaled.transitional_by_partner.values()):
        reasons.append(StopReason.TRANSITIONAL_PARTNER_LIMIT)
    return tuple(reasons)


def _sales_column(
    rate: Rate, group: Group, rounding: RuleSet, base_rounding: RuleSet, trace: Trace
) -> RateColumn:
    name = label(rate)
    gross = sum(group.sales.values())
    consideration = rounding.round(gross * 10_000, rate.gross)
    base = trace.step(
        f"課税標準額（{name}） = 税込の課税売上 × 100 ÷ {rate.gross / 100:g}",
        {"税込の課税売上": gross, "税抜の対価": consideration},
        base_rounding.round(consideration),
        base_rounding.reference(),
        target=f"columns.{name}.base",
    )
    tax = trace.step(
        f"売上税額（{name}） = 課税標準額 × {name}",
        {"課税標準額": base},
        rounding.round(base * rate.national, 10_000),
        rounding.reference(),
        target=f"columns.{name}.tax",
    )

    def included(title: str, amount: int, item: str) -> int:
        if amount == 0:
            return 0
        return trace.step(
            f"{title}（{name}）",
            {"税込の額": amount},
            rounding.round(amount * rate.national, rate.gross),
            rounding.reference(),
            target=f"columns.{name}.{item}",
        )

    return RateColumn(
        consideration=consideration,
        base=base,
        tax=tax,
        credit=0,
        returns=included("返還等対価に係る税額", sum(group.returns.values()), "returns"),
        bad_debt=included("貸倒れに係る税額", group.bad_debt, "bad_debt"),
        recovery=included("貸倒回収に係る消費税額", group.recovery, "recovery"),
    )


def _with_credit(column: RateColumn, credit: int) -> RateColumn:
    """仕入の返品が多く、控除が負になる分は、控除過大調整税額として売上税額に足す。"""
    return replace(column, credit=max(0, credit), excess=max(0, -credit))


def _settle(
    data: TaxInput, columns: Mapping[Rate, RateColumn], rules: Rules, trace: Trace
) -> Totals:
    year = TaxYear(data.year)
    payment = rules.find(codes.CONSUMPTION_TAX_PAYMENT_ROUNDING, year)
    refund = rules.find(codes.CONSUMPTION_TAX_REFUND_ROUNDING, year)
    local_rule = rules.find(codes.LOCAL_CONSUMPTION_TAX_RATIO, year)
    ratio = local_rule.ratio()
    tax = sum(c.tax for c in columns.values())
    excess = sum(c.excess + c.recovery for c in columns.values())
    deduction = sum(c.deduction for c in columns.values())
    balance = tax + excess - deduction
    national = trace.step(
        "差引税額 = 売上税額 + 控除過大調整税額 − 控除税額（還付は 0）",
        {"売上税額": tax, "控除過大調整税額": excess, "控除税額": deduction},
        payment.round(max(0, balance)),
        payment.reference(),
        target="totals.national",
    )
    national_refund = max(0, -balance)
    local = trace.step(
        "地方消費税 = 差引税額 × 22/78",
        {"差引税額": national},
        payment.round(national * ratio.num, ratio.den),
        local_rule.reference(local_rule.row()),
        payment.reference(),
        target="totals.local",
    )
    local_refund = refund.round(national_refund * ratio.num, ratio.den)
    if national_refund:
        trace.step(
            "地方消費税の還付 = 控除不足還付税額 × 22/78",
            {"控除不足還付税額": national_refund},
            local_refund,
            local_rule.reference(local_rule.row()),
            refund.reference(),
            target="totals.local_refund",
        )
    return Totals(
        base=sum(c.base for c in columns.values()),
        tax=tax,
        excess=excess,
        credit=sum(c.credit for c in columns.values()),
        returns=sum(c.returns for c in columns.values()),
        bad_debt=sum(c.bad_debt for c in columns.values()),
        national_refund=national_refund,
        national=national,
        interim_national=data.interim_national,
        local_refund=local_refund,
        local=local,
        interim_local=data.interim_local,
    )
