"""登録した仕訳の集計。

金額は、借方を正、貸方を負とする。打ち消した仕訳と反対仕訳は、どちらも数える。
"""

from collections import defaultdict
from datetime import date

from sqlalchemy import Connection, case, func, select

from books.store import schema
from books.types.balances import AccountInfo, Movement

# 軽減税率の税区分
_REDUCED = ("REDUCED_FOOD", "REDUCED_NEWSPAPER")


def accounts(connection: Connection) -> list[AccountInfo]:
    """使わない科目も含む、すべての科目。並べる順。"""
    a = schema.account
    query = select(a.c.code, a.c.name, a.c.category, a.c.report_line)
    return [
        AccountInfo(r.code, r.name, r.category, r.report_line)
        for r in connection.execute(query.order_by(a.c.sort_order, a.c.code))
    ]


def yearly_totals(connection: Connection) -> tuple[dict[str, int], dict[int, dict[str, int]]]:
    """開始仕訳の科目ごとの合計と、開始仕訳を除く、年分と科目ごとの合計。"""
    x = schema.posted_line
    is_opening = x.c.base_kind == "OPENING"
    first: dict[str, int] = {}
    totals: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for year, account, opening, amount in connection.execute(
        select(x.c.year, x.c.account_code, is_opening, func.sum(x.c.signed_amount)).group_by(
            x.c.year, x.c.account_code, is_opening
        )
    ):
        if opening:
            first[account] = amount
        else:
            totals[year][account] += amount
    return first, totals


def movements(
    connection: Connection, start: date, end: date, *, include_adjustments: bool
) -> list[Movement]:
    """start から end までの、月と科目ごとの動き。開始仕訳を除く。"""
    x = schema.posted_line
    month = func.substr(x.c.entry_date, 6, 2)
    is_adjustment = x.c.base_kind == "ADJUSTMENT"
    query = (
        select(
            x.c.year,
            month.label("month"),
            x.c.account_code,
            is_adjustment.label("is_adjustment"),
            func.sum(x.c.signed_amount).label("amount"),
        )
        .where(
            x.c.entry_date >= start.isoformat(),
            x.c.entry_date <= end.isoformat(),
            x.c.base_kind != "OPENING",
        )
        .group_by(x.c.year, month, x.c.account_code, is_adjustment)
    )
    if not include_adjustments:
        query = query.where(~is_adjustment)
    return [
        Movement(r.year, int(r.month), r.account_code, bool(r.is_adjustment), r.amount)
        for r in connection.execute(query)
        if r.amount
    ]


def by_partner(connection: Connection, year: int, report_line: str) -> dict[str | None, int]:
    """決算書の行の、取引先ごとの合計。取引先の無い行は None。開始仕訳を除く。"""
    x, a = schema.posted_line, schema.account
    rows = connection.execute(
        select(x.c.partner_id, func.sum(x.c.signed_amount))
        .join(a, a.c.code == x.c.account_code)
        .where(x.c.year == year, a.c.report_line == report_line, x.c.base_kind != "OPENING")
        .group_by(x.c.partner_id)
    )
    return {row[0]: row[1] for row in rows}


def by_partner_before(connection: Connection, year: int, account_code: str) -> dict[str, int]:
    """year より前の年分の、取引先ごとの合計。開始仕訳も数え、取引先の無い行を除く。"""
    x = schema.posted_line
    rows = connection.execute(
        select(x.c.partner_id, func.sum(x.c.signed_amount))
        .where(x.c.account_code == account_code, x.c.year < year, x.c.partner_id.is_not(None))
        .group_by(x.c.partner_id)
    )
    return {row[0]: row[1] for row in rows}


def reduced_rate(connection: Connection, year: int, report_line: str) -> int:
    """決算書の行のうち、軽減税率の税区分の合計。"""
    x, a, t = schema.posted_line, schema.account, schema.tax_category
    total = connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0))
        .join(a, a.c.code == x.c.account_code)
        .join(t, t.c.code == x.c.tax_category_code)
        .where(x.c.year == year, a.c.report_line == report_line, t.c.rate_kind.in_(_REDUCED))
    ).scalar_one()
    return int(total)


def expenses_by_partner(connection: Connection, year: int) -> dict[tuple[str, str], int]:
    """費用の、科目と取引先ごとの合計。取引先の無い行を除く。"""
    x, a = schema.posted_line, schema.account
    return {
        (r.account_code, r.partner_id): r.amount
        for r in connection.execute(
            select(x.c.account_code, x.c.partner_id, func.sum(x.c.signed_amount).label("amount"))
            .join(a, a.c.code == x.c.account_code)
            .where(x.c.year == year, a.c.category == "EXPENSE", x.c.partner_id.is_not(None))
            .group_by(x.c.account_code, x.c.partner_id)
        )
    }


def expense_payments(
    connection: Connection, year: int
) -> dict[tuple[str, str | None], tuple[int, int]]:
    """費用の、科目と取引先ごとの、支払った額と、年末の家事按分（負の額）。"""
    x, a, e = schema.posted_line, schema.account, schema.journal_entry
    # 按分を登録し直したときの反対仕訳は、もとの仕訳の種類で見分ける
    original = e.alias()
    kind = func.coalesce(e.c.adjustment_type, original.c.adjustment_type, "")
    is_share = kind == "APPORTIONMENT"
    return {
        (r.account_code, r.partner_id): (r.paid, r.share)
        for r in connection.execute(
            select(
                x.c.account_code,
                x.c.partner_id,
                func.sum(case((is_share, 0), else_=x.c.signed_amount)).label("paid"),
                func.sum(case((is_share, x.c.signed_amount), else_=0)).label("share"),
            )
            .join(a, a.c.code == x.c.account_code)
            .join(e, e.c.id == x.c.entry_id)
            .outerjoin(original, original.c.id == e.c.reverses_entry_id)
            .where(x.c.year == year, a.c.category == "EXPENSE")
            .group_by(x.c.account_code, x.c.partner_id)
        )
    }
