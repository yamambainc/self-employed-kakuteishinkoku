"""証憑と、仕訳との結び付け。"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, Connection, exists, func, select

from books.store import schema


def has_link() -> ColumnElement[bool]:
    """打ち消されていない仕訳に結び付いているか。

    訂正や取り消しで打ち消した仕訳にも、結び付けは履歴として残る。
    """
    d, k, e = schema.document, schema.document_link, schema.journal_entry
    return exists().where(
        k.c.document_id == d.c.id,
        k.c.unlinked_at.is_(None),
        ~exists().where(e.c.reverses_entry_id == k.c.journal_entry_id),
    )


@dataclass(frozen=True)
class DocumentMatch:
    """取引と合いそうな証憑と、取引先の既定の科目。"""

    id: str
    file_name: str
    partner_id: str | None
    partner_name: str | None
    account_code: str | None
    account_name: str | None


def unlinked_near(
    connection: Connection, *, kinds: Collection[str], amount: int, day: date, within_days: int
) -> list[DocumentMatch]:
    """金額が同じで、日付が day の前後 within_days 日の、仕訳に結び付いていない証憑。

    無効にした証憑を除く。使わない科目は、既定の科目として返さない。
    """
    d, p, a = schema.document, schema.partner, schema.account
    rows = connection.execute(
        select(d, p.c.name.label("partner_name"), a.c.code, a.c.name.label("account_name"))
        .outerjoin(p, p.c.id == d.c.counterparty)
        .outerjoin(a, (a.c.code == p.c.default_account_code) & (a.c.is_active == 1))
        .where(
            d.c.kind.in_(list(kinds)),
            d.c.voided_at.is_(None),
            d.c.amount == amount,
            func.abs(func.julianday(d.c.transaction_date) - func.julianday(day.isoformat()))
            <= within_days,
            ~has_link(),
        )
        .order_by(d.c.transaction_date, d.c.id)
    )
    return [
        DocumentMatch(r.id, r.file_name, r.counterparty, r.partner_name, r.code, r.account_name)
        for r in rows
    ]
