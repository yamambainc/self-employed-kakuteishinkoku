"""帳簿から、決算スナップショットの内容を作る。"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Literal

from arithmetic import Step
from closing_contract import REPORT_LINES, VERSION, ClosingContent
from closing_contract import model as m
from sqlalchemy import func, select

from books.domain import consumption_tax as tax
from books.store import schema
from books.types.details import (
    AllowanceInput,
    InterestInput,
    ProfessionalFeeInput,
    RentInput,
    WageInput,
)
from books.types.reports import IncomeStatement
from books.types.years import FiscalYear
from books.usecase import (
    assets,
    balances,
    confirmations,
    consumption_tax,
    consumption_tax_result,
    depreciation,
    details,
    receivables,
    reports,
    tax_liability,
)
from books.usecase.context import Context
from books.usecase.years import get_year

# 軽減税率の税区分
REDUCED = ("REDUCED_FOOD", "REDUCED_NEWSPAPER")


def bookkeeping(ctx: Context, year: int) -> m.Bookkeeping:
    """最初と最後の仕訳の入力日時。"""
    e = schema.journal_entry
    first, last = ctx.connection.execute(
        select(func.min(e.c.posted_at), func.max(e.c.posted_at)).where(
            e.c.year == year, e.c.state == "POSTED"
        )
    ).one()
    return m.Bookkeeping(is_double_entry=True, first_posted_at=first, last_posted_at=last)


def build(
    ctx: Context, year: int, kind: Literal["FINAL", "TRIAL"], posted: m.Bookkeeping
) -> ClosingContent:
    """posted は、試算で仕訳をみなす前に求めた、入力日時。"""
    fiscal_year = get_year(ctx, year)
    rules = _Rules()
    items, traces = _depreciation(ctx, year, rules)
    statement = reports.income_statement_of(
        ctx, date(year, 1, 1), date(year, 12, 31), include_adjustments=True
    )
    partners = _Partners(ctx, year)
    tax_item, tax_steps = _consumption_tax(ctx, fiscal_year)
    if tax_steps:
        traces.append(m.Trace(kind="CONSUMPTION_TAX", index=None, steps=rules.add(tax_steps)))
    return ClosingContent(
        contract_version=VERSION,
        year=year,
        kind=kind,
        period=m.Period(
            start=fiscal_year.book_start_date,
            end=fiscal_year.closed_business_on or date(year, 12, 31),
            is_opened=fiscal_year.is_opening_year,
            is_closed=fiscal_year.closed_business_on is not None,
        ),
        settings=_settings(ctx, fiscal_year),
        bookkeeping=posted,
        income_statement=_income_statement(ctx, year, statement),
        balance_sheet=_balance_sheet(ctx, fiscal_year, statement.income_amount),
        breakdowns=_breakdowns(ctx, year, partners, items),
        withholdings=[
            m.Withholding(
                partner_ref=x.partner_id,
                partner=partners(x.partner_id),
                revenue_amount=x.revenue_amount,
                withheld_amount=x.withheld_amount,
                unreceived_amount=x.unreceived_amount,
            )
            for x in receivables.withholdings(ctx, year).items
        ],
        asset_disposals=_disposals(ctx, year),
        consumption_tax=tax_item,
        tax_rules=rules.items,
        traces=traces,
    )


def _settings(ctx: Context, year: FiscalYear) -> m.Settings:
    s = year.settings
    answer = confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES")
    return m.Settings(
        return_type=s.return_type,
        other_taxable_sales=answer if answer in ("NONE", "EXISTS") else None,
        consumption_tax_method=s.consumption_tax_method,
        consumption_tax_special_code=s.consumption_tax_special_code,
        taxable_from=s.taxable_from,
        tax_accounting=s.tax_accounting,
        invoice_registration_no=s.invoice_registration_no,
        invoice_registered_on=s.invoice_registered_on,
    )


# 損益と貸借


def _income_statement(ctx: Context, year: int, statement: IncomeStatement) -> m.IncomeStatement:
    rows = [
        r
        for r in statement.rows
        # 白色で使えない行は、金額があれば検査で止まる
        if not r.is_total and (r.amount or not REPORT_LINES[r.key].is_blue_only)
    ]
    monthly = {r.key: r.monthly for r in rows}
    reduced = _reduced_rate(ctx, year)
    return m.IncomeStatement(
        rows=[
            m.StatementRow(
                report_line=r.key,
                amount=r.amount,
                accounts=[m.ExtraAccount(name=a.account_name, amount=a.amount) for a in r.accounts]
                if REPORT_LINES[r.key].is_extra
                else [],
            )
            for r in rows
        ],
        income_before_deductions_amount=statement.income_amount,
        monthly=[
            m.MonthlyRow(
                month=i + 1,
                sales_amount=monthly["SALES"][i],
                purchases_amount=monthly["PURCHASES"][i],
            )
            for i in range(12)
        ],
        reduced_rate_sales_amount=reduced["SALES"],
        reduced_rate_purchases_amount=reduced["PURCHASES"],
    )


def _reduced_rate(ctx: Context, year: int) -> dict[str, int]:
    """売上と仕入のうち、軽減税率の税区分の額。"""
    x, a, t = schema.posted_line, schema.account, schema.tax_category
    found = {"SALES": 0, "PURCHASES": 0}
    for line, amount in ctx.connection.execute(
        select(a.c.report_line, func.sum(x.c.signed_amount))
        .join(a, a.c.code == x.c.account_code)
        .join(t, t.c.code == x.c.tax_category_code)
        .where(x.c.year == year, a.c.report_line.in_(list(found)), t.c.rate_kind.in_(REDUCED))
        .group_by(a.c.report_line)
    ):
        found[line] = -amount if line == "SALES" else amount
    return found


def _balance_sheet(ctx: Context, year: FiscalYear, income: int) -> m.BalanceSheet:
    accounts = balances.load_accounts(ctx)
    opening = balances.openings(ctx)[year.year]
    closing = balances.at(ctx, date(year.year, 12, 31), opening)
    rows: dict[str, list[m.BalanceAccount]] = defaultdict(list)
    for code, info in accounts.items():
        if info.category not in ("ASSET", "LIABILITY", "EQUITY"):
            continue
        before = opening.get(code, 0) * info.sign
        after = closing.get(code, 0) * info.sign
        if before or after:
            rows[info.report_line].append(
                m.BalanceAccount(name=info.name, opening_amount=before, closing_amount=after)
            )
    return m.BalanceSheet(
        rows=[
            m.BalanceRow(
                report_line=line,
                opening_amount=sum(x.opening_amount for x in rows[line]),
                closing_amount=sum(x.closing_amount for x in rows[line]),
                accounts=rows[line] if REPORT_LINES[line].is_extra else [],
            )
            for line in REPORT_LINES
            if line in rows
        ],
        income_amount=income,
    )


# 内訳


class _Partners:
    """作った時点の、取引先の名前と番号。"""

    def __init__(self, ctx: Context, year: int) -> None:
        p, r = schema.partner, schema.partner_invoice_registration
        c = ctx.connection
        end = date(year, 12, 31).isoformat()
        numbers = {
            row.partner_id: row.registration_no
            for row in c.execute(
                select(r)
                .where(r.c.valid_from <= end, r.c.valid_to >= f"{year}-01-01")
                .order_by(r.c.valid_from)
            )
        }
        self._found = {
            row.id: m.Partner(
                name=row.name,
                address=row.address,
                registration_no=numbers.get(row.id),
                corporate_number=row.corporate_number,
            )
            for row in c.execute(select(p))
        }

    def __call__(self, partner_id: str) -> m.Partner:
        return self._found[partner_id]


def _breakdowns(
    ctx: Context, year: int, partners: _Partners, items: list[m.DepreciationRow]
) -> m.Breakdowns:
    found = [x.detail for x in details.load(ctx, year)]
    allowance = next((x for x in found if isinstance(x, AllowanceInput)), None)
    return m.Breakdowns(
        sales_by_partner=_by_partner(ctx, year, "SALES", partners),
        purchases_by_partner=_by_partner(ctx, year, "PURCHASES", partners),
        depreciation=items,
        wages=[
            m.WageRow(
                name=x.name,
                age=x.age,
                months=x.months,
                salary_amount=x.salary_amount,
                bonus_amount=x.bonus_amount,
                withheld_amount=x.withheld_amount,
            )
            for x in found
            if isinstance(x, WageInput)
        ],
        rents=[
            m.RentRow(
                partner=partners(x.partner_id),
                property=x.property,
                key_money_amount=x.key_money_amount,
                rent_amount=x.rent_amount,
                expense_amount=x.expense_amount,
            )
            for x in found
            if isinstance(x, RentInput)
        ],
        interests=[
            m.InterestRow(
                partner=partners(x.partner_id),
                closing_debt_amount=x.closing_debt_amount,
                interest_amount=x.interest_amount,
                expense_amount=x.expense_amount,
            )
            for x in found
            if isinstance(x, InterestInput)
        ],
        professional_fees=[
            m.ProfessionalFeeRow(
                partner=partners(x.partner_id),
                fee_amount=x.fee_amount,
                expense_amount=x.expense_amount,
                withheld_amount=x.withheld_amount,
            )
            for x in found
            if isinstance(x, ProfessionalFeeInput)
        ],
        bad_debt_allowance=m.BadDebtAllowance(
            individual_amount=allowance.individual_amount,
            collective_base_amount=allowance.collective_base_amount,
            collective_limit_amount=details.allowance_limit(ctx, year, allowance),
            collective_amount=allowance.collective_amount,
        )
        if allowance
        else None,
    )


def _by_partner(
    ctx: Context, year: int, line: Literal["SALES", "PURCHASES"], partners: _Partners
) -> list[m.PartnerAmount]:
    """金額の大きい順。取引先の無い仕訳は、最後の 1 行にまとめる。"""
    x, a = schema.posted_line, schema.account
    sign = -1 if line == "SALES" else 1
    totals = {
        partner_id: amount * sign
        for partner_id, amount in ctx.connection.execute(
            select(x.c.partner_id, func.sum(x.c.signed_amount))
            .join(a, a.c.code == x.c.account_code)
            .where(x.c.year == year, a.c.report_line == line, x.c.base_kind != "OPENING")
            .group_by(x.c.partner_id)
        )
        if amount
    }
    named = [
        m.PartnerAmount(partner=partners(partner_id), amount=amount)
        for partner_id, amount in totals.items()
        if partner_id is not None
    ]
    named.sort(key=lambda row: (-row.amount, row.partner.name if row.partner else ""))
    if None in totals:
        named.append(m.PartnerAmount(partner=None, amount=totals[None]))
    return named


class _Rules:
    """計算に使った税マスタの値。同じ値は 1 つにまとめる。"""

    def __init__(self) -> None:
        self.items: list[m.RuleUse] = []

    def add(self, steps: Sequence[Step]) -> list[m.TraceStep]:
        found = []
        for step in steps:
            indexes = []
            for rule in step.rules:
                use = m.RuleUse(
                    code=rule.code,
                    valid_from=rule.valid_from,
                    valid_to=rule.valid_to,
                    values=dict(rule.values),
                    source_title=rule.source_title,
                    source_url=rule.source_url,
                )
                if use not in self.items:
                    self.items.append(use)
                indexes.append(self.items.index(use))
            found.append(
                m.TraceStep(
                    formula=step.formula,
                    inputs=dict(step.inputs),
                    result=step.result,
                    target=step.target,
                    rules=indexes,
                )
            )
        return found


def _depreciation(
    ctx: Context, year: int, rules: _Rules
) -> tuple[list[m.DepreciationRow], list[m.Trace]]:
    rows = []
    traces = []
    for i, (asset, result) in enumerate(depreciation.results(ctx, year)):
        rows.append(
            m.DepreciationRow(
                name=asset.name,
                quantity=asset.quantity,
                asset_class=asset.asset_class,
                treatment=asset.treatment,
                acquired_on=asset.acquired_on,
                service_started_on=asset.service_started_on,
                acquisition_amount=asset.acquisition_amount,
                base_amount=result.base,
                useful_life_years=asset.useful_life_years,
                rate_num=result.rate.num if result.rate else None,
                rate_den=result.rate.den if result.rate else None,
                revised_cost_amount=result.revised_cost,
                guarantee_amount=result.guarantee,
                months=result.months,
                depreciation_amount=result.depreciation,
                business_num=result.business_ratio.num,
                business_den=result.business_ratio.den,
                expense_amount=result.expense,
                closing_book_amount=result.closing_book,
                disposed_on=asset.disposal.disposed_on
                if asset.disposal and asset.disposal.disposed_on.year <= year
                else None,
                is_converted=asset.is_converted,
            )
        )
        traces.append(m.Trace(kind="DEPRECIATION", index=i, steps=rules.add(result.steps)))
    return rows, traces


# 税


def _disposals(ctx: Context, year: int) -> list[m.AssetDisposal]:
    """譲渡所得になる資産の売却。"""
    found = []
    for asset in assets.list_assets(ctx).items:
        sold = asset.disposal
        if (
            sold is None
            or sold.kind != "SOLD"
            or sold.disposed_on.year != year
            or asset.treatment in assets.BUSINESS_INCOME_TREATMENTS
        ):
            continue
        ratio = depreciation.ratio_at_disposal(ctx, asset)
        ids = [e.id for e in sold.entries]
        found.append(
            m.AssetDisposal(
                name=asset.name,
                asset_class=asset.asset_class,
                acquired_on=asset.acquired_on,
                service_started_on=asset.service_started_on,
                disposed_on=sold.disposed_on,
                acquisition_amount=asset.acquisition_amount,
                book_amount=asset.history[-1].closing_book_amount if asset.history else 0,
                proceeds_amount=_without_tax(ctx, ids, "SALE", sold.proceeds_amount),
                expense_amount=_without_tax(ctx, ids, "PURCHASE", sold.expense_amount),
                business_num=ratio.num,
                business_den=ratio.den,
            )
        )
    return found


def _without_tax(ctx: Context, entry_ids: list[str], side: str, amount: int) -> int:
    """税抜経理で分けた消費税を、資産全体の額から除く。家事の分には、消費税が無い。"""
    x, t = schema.posted_line, schema.tax_category
    gross, net = ctx.connection.execute(
        select(func.sum(x.c.gross_amount), func.sum(x.c.amount))
        .join(t, t.c.code == x.c.tax_category_code)
        .where(x.c.entry_id.in_(entry_ids), t.c.side == side)
    ).one()
    return amount - ((gross or 0) - (net or 0))


def _consumption_tax(ctx: Context, year: FiscalYear) -> tuple[m.ConsumptionTax, Sequence[Step]]:
    s = year.settings
    judged = tax_liability.judge(ctx, year)
    outcome = consumption_tax.calculate(ctx, year)
    result = outcome.result if outcome else None
    if outcome is None:
        reason = _unchecked_reason(ctx, year, judged)
    else:
        reason = "。".join((*outcome.errors, *outcome.stopped)) or None
    return m.ConsumptionTax(
        status="EXEMPT" if outcome is None else "CALCULATED" if result else "NOT_CALCULATED",
        reason=reason,
        liability_checked=reason is None if outcome is None else judged.is_taxable is not None,
        base_period_sales_amount=judged.past.base,
        interim_national_amount=s.interim_national_amount,
        interim_local_amount=s.interim_local_amount,
        method=result.method.value if result else None,
        special_code=result.detail.code
        if result and isinstance(result.detail, tax.SpecialDetail)
        else None,
        annual_amount=result.totals.annual if result else None,
        balance_amount=result.totals.balance if result else None,
        result=consumption_tax_result.to_contract(result) if result else None,
    ), result.steps if result else ()


def _unchecked_reason(
    ctx: Context, year: FiscalYear, judged: tax_liability.Judgement
) -> str | None:
    """免税でよいかを、判定できていない理由。"""
    other = confirmations.answer(ctx, year.year, "OTHER_TAXABLE_SALES")
    if other is None:
        return "帳簿に無い課税売上げの有無を確かめていない"
    if other == "EXISTS":
        return "帳簿に無い課税売上げがある"
    if judged.is_taxable is None:
        return "過去の課税売上高が分からず、納税義務を判定できない"
    return "課税事業者になる条件に当たる" if judged.is_taxable else None
