"""消費税の精算の仕訳と、経理方式に合わない仕訳。"""

from datetime import date
from typing import Any

from service_platform.problems import conflict
from sqlalchemy import Row, func, select

from books.domain import consumption_tax as tax
from books.store import schema
from books.store.tax import DatabaseRules
from books.types.accounts import ReadOnlyRole
from books.types.adjustments import (
    AdjustmentPlan,
    ApplyInput,
    CalculationProblem,
    PlannedEntry,
    PlannedLine,
    Status,
)
from books.types.journal import AdjustmentType
from books.types.years import FiscalYear
from books.usecase import (
    accounts,
    adjustments,
    balances,
)
from books.usecase.consumption_tax import calculate
from books.usecase.context import Context
from books.usecase.tax_periods import taxable_periods
from books.usecase.years import get_year

KIND: AdjustmentType = "CONSUMPTION_TAX"


def interim_paid(ctx: Context, year: FiscalYear) -> int:
    """その年分の帳簿の、中間納付の額。"""
    is_excluded = year.settings.tax_accounting == "EXCLUDED"
    role: ReadOnlyRole = "INTERIM_TAX_ASSET" if is_excluded else "INTERIM_TAX_EXPENSE"
    return _balance(ctx, year.year, role)


def _balance(ctx: Context, year: int, role: ReadOnlyRole) -> int:
    """精算の仕訳の前の、その年の動き。借方を正とする。"""
    x, e = schema.posted_line, schema.journal_entry
    original = e.alias()
    account = accounts.role_account(ctx, role).code
    is_settlement = func.coalesce(original.c.adjustment_type, e.c.adjustment_type).is_(KIND)
    total = ctx.connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0))
        .join(e, e.c.id == x.c.entry_id)
        .outerjoin(original, original.c.id == e.c.reverses_entry_id)
        .where(x.c.year == year, x.c.account_code == account, ~func.coalesce(is_settlement, 0))
    ).scalar_one()
    return int(total)


def plan(ctx: Context, year: int) -> AdjustmentPlan:
    """精算の仕訳。計算を止めている年分では、利用者が登録した仕訳をそのまま使う。"""
    fiscal_year = get_year(ctx, year)
    outcome = calculate(ctx, fiscal_year)
    if outcome is None:
        return adjustments.plan(ctx, year, KIND, [])
    if outcome.result is None:
        problems = [
            CalculationProblem(code=code, message=message)
            for code, messages in (
                ("consumption_tax_not_calculable", outcome.errors),
                ("consumption_tax_stopped", outcome.stopped),
            )
            for message in messages
        ]
        planned = adjustments.plan(ctx, year, KIND, [], problems, basis="stopped")
        status: Status = "CURRENT" if planned.registered else "MISSING"
        if not planned.registered and fiscal_year.settings.tax_accrued_in == "NEXT_YEAR":
            status = "NONE"
        return planned.model_copy(update={"status": status})
    entries = _settlement(ctx, fiscal_year, outcome.result)
    return adjustments.plan(ctx, year, KIND, entries, basis=outcome.result.totals.annual)


def _settlement(ctx: Context, year: FiscalYear, result: tax.TaxResult) -> list[PlannedEntry]:
    s = year.settings
    if s.tax_accounting == "INCLUDED" and s.tax_accrued_in == "NEXT_YEAR":
        return []
    is_excluded = s.tax_accounting == "EXCLUDED"
    lines = tax.settlement_entry(
        result.totals,
        tax_excluded=is_excluded,
        interim_paid=interim_paid(ctx, year),
        output_tax=-_balance(ctx, year.year, "OUTPUT_TAX") if is_excluded else 0,
        input_tax=_balance(ctx, year.year, "INPUT_TAX") if is_excluded else 0,
    )
    if not lines:
        return []
    codes_by_role: dict[str, tuple[str, str | None]] = {
        # 精算の仕訳は、消費税の計算に入れない
        "TAX_EXPENSE": ("taxes_and_dues", "purchase_out_of_scope"),
        "OTHER_EXPENSE": ("miscellaneous", "purchase_out_of_scope"),
        "OTHER_INCOME": ("other_income", "sale_out_of_scope"),
        "TAX_RECEIVABLE": ("other_receivables", None),
        "TAX_PAYABLE": (accounts.role_account(ctx, "TAX_PAYABLE").code, None),
        "OUTPUT_TAX": (accounts.role_account(ctx, "OUTPUT_TAX").code, None),
        "INPUT_TAX": (accounts.role_account(ctx, "INPUT_TAX").code, None),
        "INTERIM_TAX_ASSET": (accounts.role_account(ctx, "INTERIM_TAX_ASSET").code, None),
    }
    return [
        PlannedEntry(
            key="settlement",
            entry_date=date(year.year, 12, 31),
            description=f"{year.year} 年分の消費税",
            lines=[
                PlannedLine(
                    side=x.side,
                    account_code=codes_by_role[x.role][0],
                    amount=x.amount,
                    tax_category_code=codes_by_role[x.role][1],
                    tax_date=date(year.year, 12, 31) if codes_by_role[x.role][1] else None,
                )
                for x in lines
            ],
        )
    ]


def apply(ctx: Context, year: int, data: ApplyInput) -> AdjustmentPlan:
    planned = plan(ctx, year)
    adjustments.check_hash(planned, data)
    if planned.problems:
        raise conflict(
            "consumption_tax_not_calculable",
            "消費税を計算できません",
            reasons=[p.message for p in planned.problems],
        )
    adjustments.apply(ctx, planned, KIND)
    return plan(ctx, year)


def remaining_balances(ctx: Context, year: FiscalYear) -> list[str]:
    """年分の終わりに、0 になっていない消費税の科目。税込経理では、使わない科目。"""
    current = balances.at(ctx, date(year.year, 12, 31), balances.openings(ctx)[year.year])
    roles: tuple[ReadOnlyRole, ...] = ("OUTPUT_TAX", "INPUT_TAX", "INTERIM_TAX_ASSET")
    found = [accounts.role_account(ctx, role) for role in roles]
    return [f"{a.name} {abs(current[a.code]):,} 円" for a in found if current.get(a.code)]


def _split_is_zero(ctx: Context, line: Row[Any]) -> bool:
    """控除の割合が小さく、分ける額が 0 円になる行か。分けていなくてよい。"""
    if line.invoice_status != "TRANSITIONAL":
        return False
    rules, day = DatabaseRules(ctx.connection), date.fromisoformat(line.tax_date)
    calculated = tax.split_line(line.gross_amount, line.rate_kind, day, rules).tax
    parts = tax.split_line(
        line.gross_amount,
        line.rate_kind,
        day,
        rules,
        invoice_status="TRANSITIONAL",
        # 請求書の税額を入れた行だけ、その額から求める
        stated_tax=None if line.tax_amount == calculated else line.tax_amount,
    )
    return parts.tax == 0


def unmatched_entries(ctx: Context, year: FiscalYear) -> set[str]:
    """経理方式と、消費税の行の分け方が合わない仕訳。経理方式を変えた後に残る。"""
    x, t, e = schema.posted_line, schema.tax_category, schema.journal_entry
    undone = e.alias()
    s, periods = year.settings, taxable_periods(ctx)
    is_excluded = s.tax_accounting == "EXCLUDED"
    found: set[str] = set()
    for r in ctx.connection.execute(
        select(x, t.c.rate_kind)
        .join(t, t.c.code == x.c.tax_category_code)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year.year,
            x.c.kind.in_(("NORMAL", "ADJUSTMENT")),
            undone.c.id.is_(None),
            t.c.treatment == "TAXABLE",
        )
    ):
        should = (
            is_excluded
            and s.taxable_from is not None
            and date.fromisoformat(r.entry_date) >= s.taxable_from
            and any(p.covers(date.fromisoformat(r.tax_date)) for p in periods)
            and r.invoice_status != "NONE"
            and r.tax_amount > 0
        )
        is_split = r.gross_amount != r.amount
        if is_split != should and not (should and _split_is_zero(ctx, r)):
            found.add(r.entry_id)
    return found
