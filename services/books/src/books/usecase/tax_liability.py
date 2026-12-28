"""消費税の納税義務の判定。"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from taxrules import RuleMissingError, TaxYear, codes

from books.domain import consumption_tax as tax
from books.store.tax import DatabaseRules, special_codes
from books.types.consumption_tax import (
    TaxOptions,
    TaxStatus,
    TaxStatusQuery,
)
from books.types.transactions import TransactionQuery
from books.types.years import FiscalYear, Settings
from books.usecase import (
    confirmations,
    transactions,
)
from books.usecase.context import Context
from books.usecase.tax_lines import tax_lines
from books.usecase.tax_periods import taxable_periods
from books.usecase.years import list_years


@dataclass(frozen=True)
class PastSales:
    """基準期間と特定期間の課税売上高。設定の入力を優先し、無ければ帳簿から求める。"""

    base: int | None
    specified: int | None


def past_sales(ctx: Context, year: FiscalYear) -> PastSales:
    s, y = year.settings, year.year
    base, specified = s.base_period_sales_amount, s.specified_period_sales_amount
    if base is None:
        base = _past_sales(ctx, date(y - 2, 1, 1), date(y - 2, 12, 31))
    if specified is None:
        specified = _past_sales(ctx, date(y - 1, 1, 1), date(y - 1, 6, 30))
    return PastSales(base, specified)


def _past_sales(ctx: Context, start: date, end: date) -> int | None:
    """帳簿から求めた、過去の期間の課税売上高。帳簿で分からなければ None。"""
    year = next((y for y in list_years(ctx).items if y.year == start.year), None)
    if year is None or (year.book_start_date > start and not year.is_opening_year):
        return None
    if confirmations.answer(ctx, start.year, "OTHER_TAXABLE_SALES") != "NONE":
        return None
    unposted = TransactionQuery(status="unposted", date_from=start, date_to=end)
    if transactions.search(ctx, unposted, None, 1).total:
        # 仕訳していない売上があると、少なく出る
        return None
    lines = tax_lines(ctx, start, end, None)
    return tax.taxable_sales(
        lines, tax.Period(start, end), taxable_periods(ctx), DatabaseRules(ctx.connection)
    )


def liability_input(year: FiscalYear, past: PastSales) -> tax.LiabilityInput:
    s = year.settings
    return tax.LiabilityInput(
        year=year.year,
        is_registered=is_registered(s, year.year),
        has_elected=s.has_taxable_election,
        base_period_sales=past.base,
        specified_period_sales=past.specified,
        specified_period_salary=s.specified_period_salary_amount,
        is_restricted=s.is_exemption_restricted,
    )


def is_registered(settings: Settings, year: int) -> bool:
    """その年に、適格請求書発行事業者の登録を受けているか。登録日が空なら、受けているとみなす。"""
    return settings.invoice_registration_no is not None and (
        settings.invoice_registered_on is None
        or settings.invoice_registered_on <= date(year, 12, 31)
    )


@dataclass(frozen=True)
class Judgement:
    """設定と、過去の課税売上高からの判定。"""

    past: PastSales
    # 課税事業者か。金額が足りず、判定できなければ None
    is_taxable: bool | None
    reasons: tuple[tax.LiabilityReason, ...]
    # 設定が条件に合わない理由
    findings: tuple[str, ...]


def judge(ctx: Context, year: FiscalYear) -> Judgement:
    rules, s = DatabaseRules(ctx.connection), year.settings
    past = PastSales(s.base_period_sales_amount, s.specified_period_sales_amount)
    try:
        past = past_sales(ctx, year)
        data = liability_input(year, past)
        liability = tax.judge_liability(data, rules)
    except RuleMissingError:
        # 税マスタに値の無い年分は、判定しない
        return Judgement(past, None, (), ())
    is_taxable, is_exempt = liability.is_taxable, s.consumption_tax_method == "EXEMPT"
    findings = []
    if is_exempt and is_taxable:
        findings.append("課税事業者になる条件に当たるのに、免税の設定です")
    if not is_exempt and is_taxable is False:
        findings.append("課税事業者になる条件に当たらないのに、課税事業者の設定です")
    if s.consumption_tax_special_code and tax.can_use_special(data, rules) is False:
        findings.append("2 割特例などは、インボイスの登録をしなければ免税だった年分だけで使えます")
    if (
        s.consumption_tax_method == "SIMPLIFIED"
        and tax.can_use_simplified(year.year, past.base, rules, has_notice=True) is False
    ):
        findings.append("基準期間の課税売上高が 5,000 万円を超えるので、簡易課税を使えません")
    return Judgement(past, is_taxable, liability.reasons, tuple(findings))


LIABILITY_REASONS = {
    tax.LiabilityReason.REGISTERED: "インボイスの登録を受けている",
    tax.LiabilityReason.ELECTED: "課税事業者選択届出書の効力がある",
    tax.LiabilityReason.BASE_PERIOD_SALES: "2 年前の売上が境界額を超える",
    tax.LiabilityReason.SPECIFIED_PERIOD_SALES: "前の年の 1〜6 月の売上と給与が境界額を超える",
    tax.LiabilityReason.RESTRICTED: "免税事業者になれない年に当たる",
}


def options(ctx: Context, year: int) -> TaxOptions:
    return TaxOptions(special_codes=sorted(special_codes(ctx.connection, year)))


def status(ctx: Context, q: TaxStatusQuery) -> TaxStatus:
    """最初の年分の設定を選ぶための、納税義務の判定。"""
    rules = DatabaseRules(ctx.connection)
    last_day = date(q.year, 12, 31)
    data = tax.LiabilityInput(
        year=q.year,
        is_registered=q.is_registered and (q.registered_on is None or q.registered_on <= last_day),
        has_elected=q.has_taxable_election,
        base_period_sales=q.base_period_sales_amount,
        specified_period_sales=q.specified_period_sales_amount,
        specified_period_salary=q.specified_period_salary_amount,
        is_restricted=q.is_exemption_restricted,
    )
    found = tax.judge_liability(data, rules)
    limits = rules.find(codes.CONSUMPTION_TAX_LIABILITY_LIMIT, TaxYear(q.year))
    special = tax.can_use_special(data, rules)
    method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"] | None = None
    if found.is_taxable:
        simplified = tax.can_use_simplified(
            q.year, q.base_period_sales_amount, rules, has_notice=q.has_simplified_notice
        )
        # 届出があって売上が分からないときは、届出のとおりとする
        method = "STANDARD" if simplified is False else "SIMPLIFIED"
    elif found.is_taxable is False:
        method = "EXEMPT"
    return TaxStatus(
        is_taxable=found.is_taxable,
        reasons=[LIABILITY_REASONS[r] for r in found.reasons],
        consumption_tax_method=method,
        taxable_from=_taxable_from(q, found) if found.is_taxable else None,
        special_code=None if special is False else tax.special_code(q.year, rules),
        is_special_available=special,
        missing=[r.value for r in found.unknown],
        sales_limit_amount=limits.amount("BASE_PERIOD_SALES"),
    )


def _taxable_from(q: TaxStatusQuery, found: tax.Liability) -> date:
    """登録だけで課税事業者になる年は登録日、ほかは 1 月 1 日。"""
    first = date(q.year, 1, 1)
    if found.reasons == (tax.LiabilityReason.REGISTERED,) and q.registered_on:
        return max(first, q.registered_on)
    return first
