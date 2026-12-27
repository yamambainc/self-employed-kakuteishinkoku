"""決算書の内訳のうち、仕訳だけからは作れない情報。"""

import json
from collections import Counter, defaultdict
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import Row, case, func, select
from taxrules import TaxYear, codes

from books.store import schema
from books.store.tax import DatabaseRules
from books.usecase import balances
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT
from books.usecase.years import get_year, year_closed

Yen = Annotated[int, Field(ge=0, le=MAX_AMOUNT)]
Kind = Literal["WAGE", "RENT", "INTEREST", "PROFESSIONAL_FEE", "BAD_DEBT_ALLOWANCE"]


class WageInput(Input):
    kind: Literal["WAGE"]
    name: str = Field(min_length=1, max_length=60)
    age: int | None = Field(default=None, ge=0, le=150)
    months: int = Field(ge=1, le=12)
    salary_amount: Yen
    bonus_amount: Yen = 0
    withheld_amount: Yen = 0


class RentInput(Input):
    kind: Literal["RENT"]
    partner_id: str
    # 賃借物件
    property: str = Field(min_length=1, max_length=100)
    key_money_amount: Yen = 0
    rent_amount: Yen
    expense_amount: Yen


class InterestInput(Input):
    """金融機関への支払いは入れない。"""

    kind: Literal["INTEREST"]
    partner_id: str
    closing_debt_amount: Yen
    interest_amount: Yen
    expense_amount: Yen


class ProfessionalFeeInput(Input):
    kind: Literal["PROFESSIONAL_FEE"]
    partner_id: str
    account_code: str
    fee_amount: Yen
    expense_amount: Yen
    withheld_amount: Yen = 0


class AllowanceInput(Input):
    kind: Literal["BAD_DEBT_ALLOWANCE"]
    # 個別評価で繰り入れた額
    individual_amount: Yen = 0
    # 一括評価の対象の残高と、繰り入れた額
    collective_base_amount: Yen = 0
    collective_amount: Yen = 0


DetailInput = Annotated[
    WageInput | RentInput | InterestInput | ProfessionalFeeInput | AllowanceInput,
    Field(discriminator="kind"),
]


class Detail(Output):
    id: str
    partner_name: str | None
    detail: DetailInput


class DetailSuggestion(Output):
    """科目と取引先ごとの仕訳の合計から作った案。"""

    kind: Kind
    # 取引先の無い仕訳では空
    partner_id: str | None
    partner_name: str | None
    account_code: str
    account_name: str
    # 支払いの合計と、家事按分などを除いた額
    gross_amount: int
    amount: int


class DetailCheck(Output):
    kind: Kind
    name: str
    # 科目の残高と、内訳の合計
    account_amount: int
    detail_amount: int
    is_valid: bool
    message: str | None


class DetailList(Output):
    items: list[Detail]
    suggestions: list[DetailSuggestion]
    checks: list[DetailCheck]
    # 一括評価の貸倒引当金の、対象の残高に対する限度額
    allowance_limit_amount: int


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
    t, p = schema.statement_detail, schema.partner
    rows = ctx.connection.execute(
        select(t, p.c.name.label("partner_name"))
        .outerjoin(p, p.c.id == t.c.partner_id)
        .where(t.c.year == year)
        .order_by(t.c.kind, t.c.amount.desc(), t.c.id)
    )
    return [_detail(r) for r in rows]


def _detail(row: Row[Any]) -> Detail:
    values = {"kind": row.kind, **json.loads(row.detail_json)}
    if row.partner_id:
        values["partner_id"] = row.partner_id
    return Detail(id=row.id, partner_name=row.partner_name, detail=values)


def create(ctx: Context, year: int, data: DetailInput) -> DetailList:
    _check_year(ctx, year)
    t = schema.statement_detail
    if (
        data.kind == "BAD_DEBT_ALLOWANCE"
        and ctx.connection.execute(
            select(t.c.id).where(t.c.year == year, t.c.kind == data.kind)
        ).first()
    ):
        raise conflict("detail_exists", "貸倒引当金の内訳は、登録済みです")
    ctx.connection.execute(
        t.insert().values(
            id=new_id(),
            year=year,
            created_at=now_utc(),
            actor=ctx.actor,
            **_values(ctx, year, data),
        )
    )
    return list_details(ctx, year)


def replace(ctx: Context, year: int, detail_id: str, data: DetailInput) -> DetailList:
    _check_year(ctx, year)
    before = _row(ctx, year, detail_id)
    if before.kind != data.kind:
        raise unprocessable(
            "invalid_detail", "内訳の種類は変えられません", [("/kind", before.kind)]
        )
    values = _values(ctx, year, data)
    t = schema.statement_detail
    ctx.connection.execute(t.update().where(t.c.id == detail_id).values(**values))
    ctx.audit(
        "statement_detail", detail_id, "UPDATE", {n: before._mapping[n] for n in values}, values
    )
    return list_details(ctx, year)


def delete(ctx: Context, year: int, detail_id: str) -> DetailList:
    _check_year(ctx, year)
    before = _row(ctx, year, detail_id)
    t = schema.statement_detail
    ctx.connection.execute(t.delete().where(t.c.id == detail_id))
    ctx.audit("statement_detail", detail_id, "VOID", dict(before._mapping), None)
    return list_details(ctx, year)


def _check_year(ctx: Context, year: int) -> None:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)


def _row(ctx: Context, year: int, detail_id: str) -> Row[Any]:
    t = schema.statement_detail
    row = ctx.connection.execute(
        select(t).where(t.c.id == detail_id, t.c.year == year)
    ).one_or_none()
    if row is None:
        raise not_found("内訳")
    return row


def _values(ctx: Context, year: int, data: DetailInput) -> dict[str, Any]:
    amount, expense = _amounts(data)
    partner_id = getattr(data, "partner_id", None)
    p, a = schema.partner, schema.account
    if (
        partner_id
        and not ctx.connection.execute(select(p.c.id).where(p.c.id == partner_id)).first()
    ):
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
    if (
        isinstance(data, ProfessionalFeeInput)
        and not ctx.connection.execute(
            select(a.c.code).where(a.c.code == data.account_code, a.c.category == "EXPENSE")
        ).first()
    ):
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
    return {
        "kind": data.kind,
        "partner_id": partner_id,
        "amount": amount,
        "expense_amount": expense,
        "detail_json": json.dumps(
            data.model_dump(mode="json", exclude={"kind", "partner_id"}), ensure_ascii=False
        ),
    }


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
    spent = _by_partner(ctx, year)
    names = _partner_names(ctx)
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


def _by_partner(ctx: Context, year: int) -> dict[tuple[str, str], int]:
    """科目と取引先ごとの、費用の合計。"""
    x, a = schema.posted_line, schema.account
    return {
        (r.account_code, r.partner_id): r.amount
        for r in ctx.connection.execute(
            select(x.c.account_code, x.c.partner_id, func.sum(x.c.signed_amount).label("amount"))
            .join(a, a.c.code == x.c.account_code)
            .where(x.c.year == year, a.c.category == "EXPENSE", x.c.partner_id.is_not(None))
            .group_by(x.c.account_code, x.c.partner_id)
        )
    }


def _without_partner(ctx: Context, year: int) -> dict[str, tuple[int, int]]:
    """科目ごとの、取引先の無い費用の合計と、そこから年末の家事按分を除いた額。"""
    x, e = schema.posted_line, schema.journal_entry
    is_share = func.coalesce(e.c.adjustment_type, "") == "APPORTIONMENT"
    net = func.sum(x.c.signed_amount)
    return {
        r.account_code: (r.gross, r.net)
        for r in ctx.connection.execute(
            select(
                x.c.account_code,
                func.sum(case((is_share, 0), else_=x.c.signed_amount)).label("gross"),
                net.label("net"),
            )
            .join(e, e.c.id == x.c.entry_id)
            .where(x.c.year == year, x.c.partner_id.is_(None))
            .group_by(x.c.account_code)
            .having(net > 0)
        )
    }


def _reductions(ctx: Context, year: int) -> dict[str, int]:
    """科目ごとの、取引先の無い減額。年末の家事按分など。"""
    x = schema.posted_line
    amount = func.sum(x.c.signed_amount)
    return {
        r.account_code: r.amount
        for r in ctx.connection.execute(
            select(x.c.account_code, amount.label("amount"))
            .where(x.c.year == year, x.c.partner_id.is_(None))
            .group_by(x.c.account_code)
            .having(amount < 0)
        )
    }


def _partner_names(ctx: Context) -> dict[str, str]:
    p = schema.partner
    return {r.id: r.name for r in ctx.connection.execute(select(p.c.id, p.c.name))}


def _suggestions(ctx: Context, year: int, items: list[Detail]) -> list[DetailSuggestion]:
    accounts = balances.load_accounts(ctx)
    names = _partner_names(ctx)
    known = {(x.detail.kind, getattr(x.detail, "partner_id", None)) for x in items}
    spent = _by_partner(ctx, year)
    partners = Counter(code for code, _ in spent)
    reductions = _reductions(ctx, year)
    kinds: dict[str, Kind] = {"RENT": "RENT", "INTEREST": "INTEREST"}
    found = []
    for (code, partner_id), total in sorted(spent.items(), key=lambda pair: (pair[0][0], -pair[1])):
        # 取引先が 2 つ以上あると、どの分の減額か決められない
        amount = total + (reductions.get(code, 0) if partners[code] == 1 else 0)
        kind = kinds.get(accounts[code].report_line)
        if kind is None or amount <= 0 or (kind, partner_id) in known:
            continue
        found.append(
            DetailSuggestion(
                kind=kind,
                partner_id=partner_id,
                partner_name=names[partner_id],
                account_code=code,
                account_name=accounts[code].name,
                gross_amount=total,
                amount=amount,
            )
        )
    for code, (gross, net) in sorted(_without_partner(ctx, year).items()):
        kind = kinds.get(accounts[code].report_line)
        # 仕訳に取引先の無い支払先の内訳を入れたら、案を出さない
        if kind is None or any(
            x.detail.kind == kind and (code, getattr(x.detail, "partner_id", None)) not in spent
            for x in items
        ):
            continue
        found.append(
            DetailSuggestion(
                kind=kind,
                partner_id=None,
                partner_name=None,
                account_code=code,
                account_name=accounts[code].name,
                gross_amount=gross,
                amount=net,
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
