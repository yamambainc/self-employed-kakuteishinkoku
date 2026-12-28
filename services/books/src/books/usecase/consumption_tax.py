"""消費税の計算。"""

from dataclasses import dataclass
from datetime import date

from taxrules import RuleMissingError

from books.domain import consumption_tax as tax
from books.store.tax import DatabaseRules
from books.types.years import FiscalYear
from books.usecase import (
    confirmations,
    inventory,
)
from books.usecase.context import Context
from books.usecase.tax_liability import PastSales, past_sales
from books.usecase.tax_lines import tax_lines
from books.usecase.tax_periods import taxable_periods

STOP_REASONS = {
    tax.StopReason.OTHER_TAXABLE_SALES: (
        "帳簿に無い課税売上げがあります。消費税は、すべての課税売上げを合わせて計算します"
    ),
    tax.StopReason.PARTIAL_INPUT_CREDIT: (
        "仕入税額の全額を控除できない年分です（課税売上割合が 95% 未満か、課税売上高が 5 億円超）"
    ),
    tax.StopReason.TRANSITIONAL_PARTNER_LIMIT: (
        "1 人の相手からの、インボイスの無い仕入れが、経過措置の上限を超えています"
    ),
}


_INPUT_ERRORS = {
    "simplified_category": "簡易課税の事業区分を、年分の設定で選んでください",
}


@dataclass(frozen=True)
class Outcome:
    """課税事業者の年分の計算。result か、計算できない理由の、どちらかがある。"""

    result: tax.TaxResult | None
    # 計算を止める条件。精算の仕訳は、利用者が登録する
    stopped: tuple[str, ...] = ()
    # 入力の不足。直せば計算できる
    errors: tuple[str, ...] = ()
    # 利用者への確認に答えていないだけか
    is_unanswered: bool = False


def calculate(ctx: Context, year: FiscalYear) -> Outcome | None:
    """免税の年分では None。"""
    if year.settings.consumption_tax_method == "EXEMPT":
        return None
    if confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES") is None:
        question = confirmations.QUESTIONS["OTHER_TAXABLE_SALES"]
        return Outcome(None, errors=(f"設定の「{question}」に答えてください",), is_unanswered=True)
    try:
        data = tax_input(ctx, year, past_sales(ctx, year))
        result = tax.calculate(data, DatabaseRules(ctx.connection))
    except tax.ConsumptionTaxInputError as error:
        return Outcome(None, errors=(_INPUT_ERRORS.get(error.code, str(error)),))
    except RuleMissingError as error:
        return Outcome(None, errors=(f"税マスタに値がありません（{error}）",))
    if isinstance(result, tax.Stopped):
        return Outcome(None, stopped=tuple(STOP_REASONS[r] for r in result.reasons))
    return Outcome(result)


def tax_input(ctx: Context, year: FiscalYear, past: PastSales) -> tax.TaxInput:
    s = year.settings
    assert s.taxable_from is not None
    other = confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES")
    return tax.TaxInput(
        year=year.year,
        method=tax.Method(s.consumption_tax_method),
        taxable_from=s.taxable_from,
        lines=tax_lines(ctx, date(year.year, 1, 1), date(year.year, 12, 31), s.simplified_category),
        uses_special=s.consumption_tax_special_code is not None,
        past_taxable_periods=tuple(
            p for p in taxable_periods(ctx) if p.end < date(year.year, 1, 1)
        ),
        other_taxable_sales=tax.Answer(other) if other in ("NONE", "EXISTS") else None,
        base_period_sales=past.base,
        inventory=tuple(
            tax.InventoryAdjustment(
                cost=x.cost_amount if x.kind == "OPENING" else -x.cost_amount,
                rate_kind=x.rate_kind,
                purchased_on=x.purchased_on,
                is_transitional=x.is_transitional,
            )
            for x in inventory.list_items(ctx, year.year).items
        ),
        interim_national=s.interim_national_amount or 0,
        interim_local=s.interim_local_amount or 0,
    )
