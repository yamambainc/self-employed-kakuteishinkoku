"""決算書の内訳のうち、仕訳だけからは作れない情報。"""

from collections import Counter, defaultdict
from datetime import date
from typing import Any

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from taxrules import TaxYear, codes

from books.store import accounts as stored_accounts
from books.store import balances as stored_balances
from books.store import details as store
from books.store import partners
from books.store.tax import DatabaseRules
from books.types.details import (
    AllowanceInput,
    Detail,
    DetailCheck,
    DetailInput,
    DetailList,
    DetailSuggestion,
    InterestInput,
    Kind,
    ProfessionalFeeInput,
    RentInput,
    WageInput,
)
from books.usecase import balances
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed


def list_details(ctx: Context, year: int) -> DetailList:
    items = load(ctx, year)
    allowance = next((x.detail for x in items if isinstance(x.detail, AllowanceInput)), None)
    return DetailList(
        items=items,
        suggestions=_suggestions(ctx, year, items),
        checks=checks(ctx, year),
        allowance_limit_amount=allowance_limit(ctx, year, allowance),
    )


def load(ctx: Context, year: int) -> list[Detail]:
    get_year(ctx, year)
    return store.registered(ctx.connection, year)


def create(ctx: Context, year: int, data: DetailInput) -> DetailList:
    _check_year(ctx, year)
    if data.kind == "BAD_DEBT_ALLOWANCE" and store.has_kind(ctx.connection, year, data.kind):
        raise conflict("detail_exists", "貸倒引当金の内訳は、登録済みです")
    values = _values(ctx, year, data)
    store.insert(ctx.connection, new_id(), year, values, created_at=now_utc(), actor=ctx.actor)
    return list_details(ctx, year)


def replace(ctx: Context, year: int, detail_id: str, data: DetailInput) -> DetailList:
    _check_year(ctx, year)
    before = _row(ctx, year, detail_id)
    if before["kind"] != data.kind:
        raise unprocessable(
            "invalid_detail", "内訳の種類は変えられません", [("/kind", before["kind"])]
        )
    values = _values(ctx, year, data)
    store.update(ctx.connection, detail_id, values)
    ctx.audit("statement_detail", detail_id, "UPDATE", {n: before[n] for n in values}, values)
    return list_details(ctx, year)


def delete(ctx: Context, year: int, detail_id: str) -> DetailList:
    _check_year(ctx, year)
    before = _row(ctx, year, detail_id)
    store.delete(ctx.connection, detail_id)
    ctx.audit("statement_detail", detail_id, "VOID", before, None)
    return list_details(ctx, year)


def _check_year(ctx: Context, year: int) -> None:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)


def _row(ctx: Context, year: int, detail_id: str) -> dict[str, Any]:
    found = store.find(ctx.connection, year, detail_id)
    if found is None:
        raise not_found("内訳")
    return found


def _values(ctx: Context, year: int, data: DetailInput) -> dict[str, Any]:
    amount, expense = _amounts(data)
    partner_id = getattr(data, "partner_id", None)
    if partner_id and not partners.known_ids(ctx.connection, [partner_id]):
        raise unprocessable(
            "unknown_partner",
            "登録していない取引先です",
            [("/partner_id", "取引先を選んでください")],
        )
    if expense > amount:
        raise unprocessable(
            "invalid_detail",
            "必要経費の額が、支払った額より大きくなっています",
            [("/expense_amount", f"{amount:,} 円までにしてください")],
        )
    if isinstance(data, ProfessionalFeeInput) and not _is_expense(ctx, data.account_code):
        raise unprocessable(
            "invalid_detail",
            "報酬を計上した科目を選んでください",
            [("/account_code", "経費の科目を選んでください")],
        )
    if (
        isinstance(data, AllowanceInput)
        and data.collective_amount + data.collective_base_amount
        and get_year(ctx, year).settings.return_type == "WHITE"
    ):
        raise unprocessable(
            "not_allowed_by_setting",
            "白色申告の年分では、一括評価の貸倒引当金を使えません",
            [("/collective_amount", "0 にしてください")],
        )
    return store.columns(data, amount=amount, expense_amount=expense)


def _is_expense(ctx: Context, account_code: str) -> bool:
    found = stored_accounts.find(ctx.connection, account_code)
    return found is not None and found.category == "EXPENSE"


def _amounts(data: DetailInput) -> tuple[int, int]:
    """年間の額と、必要経費に入れる額。"""
    match data:
        case WageInput():
            total = data.salary_amount + data.bonus_amount
            return total, total
        case RentInput():
            return data.rent_amount + data.key_money_amount, data.expense_amount
        case InterestInput():
            return data.interest_amount, data.expense_amount
        case ProfessionalFeeInput():
            return data.fee_amount, data.expense_amount
        case AllowanceInput():
            total = data.individual_amount + data.collective_amount
            return total, total


# 科目の残高との検査


def checks(ctx: Context, year: int) -> list[DetailCheck]:
    accounts = balances.load_accounts(ctx)
    current = balances.at(ctx, date(year, 12, 31), balances.openings(ctx)[year])

    def of(line: str) -> int:
        return sum(
            amount * accounts[code].sign
            for code, amount in current.items()
            if accounts[code].report_line == line
        )

    items = [x.detail for x in load(ctx, year)]
    totals: dict[str, int] = defaultdict(int)
    for x in items:
        totals[x.kind] += _amounts(x)[1]
    allowance = next((x for x in items if isinstance(x, AllowanceInput)), None)
    found = []
    for kind, name, line in (
        ("WAGE", "給料賃金", "WAGES"),
        ("RENT", "地代家賃", "RENT"),
    ):
        found.append(_equal(kind, name, of(line), totals[kind]))
    for name, line, amount in (
        (
            "貸倒引当金の繰り入れ（個別評価）",
            "BAD_DEBT_ALLOWANCE_INDIVIDUAL",
            allowance.individual_amount if allowance else 0,
        ),
        (
            "貸倒引当金の繰り入れ（一括評価）",
            "BAD_DEBT_ALLOWANCE_COLLECTIVE",
            allowance.collective_amount if allowance else 0,
        ),
    ):
        found.append(_equal("BAD_DEBT_ALLOWANCE", name, of(line), amount))
    found.append(_within("INTEREST", "利子割引料", of("INTEREST"), totals["INTEREST"]))
    fees: dict[tuple[str, str], int] = defaultdict(int)
    for x in items:
        if isinstance(x, ProfessionalFeeInput):
            fees[x.account_code, x.partner_id] += x.expense_amount
    spent = stored_balances.expenses_by_partner(ctx.connection, year)
    names = partners.names(ctx.connection, {partner_id for _, partner_id in fees})
    for (code, partner_id), amount in fees.items():
        name = f"{names[partner_id]}（{accounts[code].name}）"
        found.append(_within("PROFESSIONAL_FEE", name, spent.get((code, partner_id), 0), amount))
    return [x for x in found if x.account_amount or x.detail_amount]


def _equal(kind: Any, name: str, account: int, detail: int) -> DetailCheck:
    is_valid = account == detail
    return DetailCheck(
        kind=kind,
        name=name,
        account_amount=account,
        detail_amount=detail,
        is_valid=is_valid,
        message=None if is_valid else f"科目の残高と {abs(account - detail):,} 円違います",
    )


def _within(kind: Any, name: str, account: int, detail: int) -> DetailCheck:
    is_valid = detail <= account
    return DetailCheck(
        kind=kind,
        name=name,
        account_amount=account,
        detail_amount=detail,
        is_valid=is_valid,
        message=None if is_valid else f"仕訳の合計より {detail - account:,} 円多くなっています",
    )


def _suggestions(ctx: Context, year: int, items: list[Detail]) -> list[DetailSuggestion]:
    accounts = balances.load_accounts(ctx)
    known = {(x.detail.kind, getattr(x.detail, "partner_id", None)) for x in items}
    payments = stored_balances.expense_payments(ctx.connection, year)
    names = partners.names(ctx.connection, {p for _, p in payments if p})
    payees = Counter(code for (code, _), (paid, _) in payments.items() if paid > 0)
    kinds: dict[str, Kind] = {"RENT": "RENT", "INTEREST": "INTEREST"}
    found = []
    for (code, partner_id), (paid, share) in sorted(
        payments.items(), key=lambda x: (x[0][0], x[0][1] is None, -x[1][0])
    ):
        kind = kinds.get(accounts[code].report_line)
        if kind is None or paid <= 0:
            continue
        amount = paid
        if partner_id is not None:
            amount += share
        # 取引先の無い減額は、支払先が 2 つ以上あると、どの分か決められない
        if payees[code] == 1:
            other_paid, other_share = payments.get((code, None), (0, 0))
            amount += other_share + min(other_paid, 0)
        if partner_id is None:
            # 仕訳に取引先の無い支払先の内訳を入れたら、案を出さない
            is_done = any(k == kind and p and (code, p) not in payments for k, p in known)
        else:
            is_done = (kind, partner_id) in known
        if is_done or amount <= 0:
            continue
        found.append(
            DetailSuggestion(
                kind=kind,
                partner_id=partner_id,
                partner_name=names[partner_id] if partner_id else None,
                account_code=code,
                account_name=accounts[code].name,
                gross_amount=paid,
                amount=amount,
            )
        )
    return found


def allowance_limit(ctx: Context, year: int, data: AllowanceInput | None) -> int:
    """一括評価の限度額。金融業のほかの率を使う。"""
    if data is None:
        return 0
    rule = DatabaseRules(ctx.connection).find(codes.BAD_DEBT_ALLOWANCE_RATIO, TaxYear(year))
    ratio = rule.ratio("GENERAL")
    return rule.round(data.collective_base_amount * ratio.num, ratio.den)
