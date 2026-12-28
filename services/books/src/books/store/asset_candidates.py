"""固定資産かもしれない経費と、確かめた記録。"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, Connection, func, or_, select

from books.store import schema


@dataclass(frozen=True)
class ExpenseLine:
    """確かめていない経費の行。"""

    entry_id: str
    entry_no: int
    entry_date: date
    description: str
    account_code: str
    account_name: str
    amount: int


def unreviewed_expenses(
    connection: Connection,
    *,
    report_lines: Iterable[str],
    except_codes: Iterable[str],
    year: int | None = None,
    entry_ids: Collection[str] | None = None,
) -> list[ExpenseLine]:
    """固定資産でないと確かめていない、経費の借方の行。日付と番号の順。

    決算書の行が report_lines の科目と、追加用の行の科目のうち except_codes のほかを数える。
    決算の仕訳、反対仕訳、打ち消した仕訳と、台帳の資産の取得の仕訳を除く。
    """
    x, a = schema.posted_line, schema.account
    f, k = schema.fixed_asset, schema.asset_review
    undone = schema.journal_entry.alias()
    where: list[ColumnElement[bool]] = [
        x.c.kind == "NORMAL",
        x.c.side == "DEBIT",
        or_(
            a.c.report_line.in_(list(report_lines)),
            (a.c.report_line == "EXPENSE_EXTRA") & a.c.code.not_in(list(except_codes)),
        ),
        undone.c.id.is_(None),
        x.c.entry_id.not_in(select(k.c.entry_id)),
        x.c.entry_id.not_in(
            select(f.c.acquisition_entry_id).where(
                f.c.voided_at.is_(None), f.c.acquisition_entry_id.is_not(None)
            )
        ),
    ]
    if entry_ids is not None:
        where.append(x.c.entry_id.in_(entry_ids))
    if year is not None:
        where.append(x.c.year == year)
    rows = connection.execute(
        select(x, a.c.name.label("account_name"))
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(*where)
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ).all()
    return [
        ExpenseLine(
            entry_id=r.entry_id,
            entry_no=r.entry_no,
            entry_date=date.fromisoformat(r.entry_date),
            description=r.description,
            account_code=r.account_code,
            account_name=r.account_name,
            amount=r.amount,
        )
        for r in rows
    ]


def private_parts(connection: Connection, entry_ids: Collection[str]) -> dict[str, int]:
    """仕訳ごとの、事業主貸に分けた家事の分。"""
    x, a = schema.posted_line, schema.account
    found: dict[str, int] = defaultdict(int)
    for r in connection.execute(
        select(x.c.entry_id, func.sum(x.c.amount))
        .join(a, a.c.code == x.c.account_code)
        .where(
            x.c.entry_id.in_(list(entry_ids)), a.c.system_role == "OWNER_DRAW", x.c.side == "DEBIT"
        )
        .group_by(x.c.entry_id)
    ):
        found[r[0]] = r[1]
    return found


def review_reason(connection: Connection, entry_id: str) -> str | None:
    """固定資産でないと確かめたときの理由。"""
    k = schema.asset_review
    return connection.execute(select(k.c.reason).where(k.c.entry_id == entry_id)).scalar()


def insert_review(
    connection: Connection,
    review_id: str,
    entry_id: str,
    *,
    reason: str,
    reviewed_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.asset_review.insert().values(
            id=review_id, entry_id=entry_id, reason=reason, reviewed_at=reviewed_at, actor=actor
        )
    )


def debits(connection: Connection, entry_id: str) -> set[tuple[str, int]]:
    """仕訳の借方の、科目と額。"""
    x = schema.posted_line
    return {
        (r.account_code, r.amount)
        for r in connection.execute(select(x).where(x.c.entry_id == entry_id, x.c.side == "DEBIT"))
    }
