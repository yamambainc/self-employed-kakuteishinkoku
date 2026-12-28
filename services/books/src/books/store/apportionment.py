"""按分の割合と、年末に按分する支払い。"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection, select

from books.store import schema
from books.types.apportionment import ApportionmentRule, ApportionmentRuleInput
from books.types.journal import InvoiceStatus


def registered(connection: Connection) -> list[ApportionmentRule]:
    """科目、取引先、適用期間の順。"""
    t, a, p = schema.apportionment_rule, schema.account, schema.partner
    rows = connection.execute(
        select(t, a.c.name.label("account_name"), p.c.name.label("partner_name"))
        .join(a, a.c.code == t.c.account_code)
        .outerjoin(p, p.c.id == t.c.partner_id)
        .order_by(a.c.sort_order, p.c.name, t.c.valid_from)
    )
    return [
        ApportionmentRule.model_validate({n: r._mapping[n] for n in ApportionmentRule.model_fields})
        for r in rows
    ]


def insert(connection: Connection, rule_id: str, data: ApportionmentRuleInput) -> None:
    connection.execute(
        schema.apportionment_rule.insert().values(id=rule_id, **data.model_dump(mode="json"))
    )


def update(connection: Connection, rule_id: str, values: Mapping[str, Any]) -> None:
    t = schema.apportionment_rule
    connection.execute(t.update().where(t.c.id == rule_id).values(**values))


@dataclass(frozen=True)
class ExpenseLine:
    """按分する前の、経費の行。"""

    entry_date: date
    account_code: str
    partner_id: str | None
    # 借方を正とした、税込の額
    gross_amount: int
    tax_category_code: str | None
    tax_date: date | None
    tax_rule_set_id: str | None
    invoice_status: InvoiceStatus | None


def expense_lines(connection: Connection, year: int) -> list[ExpenseLine]:
    """year の、経費の科目の行。日付と番号の順。

    計算から作った仕訳、反対仕訳と、打ち消した仕訳を除く。
    """
    x, a, e = schema.posted_line, schema.account, schema.journal_entry
    undone = e.alias()
    rows = connection.execute(
        select(x)
        .join(a, a.c.code == x.c.account_code)
        .join(e, e.c.id == x.c.entry_id)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            a.c.category == "EXPENSE",
            # 打ち消した仕訳と反対仕訳は、合計で 0 円になる
            x.c.kind != "REVERSAL",
            undone.c.id.is_(None),
            # 計算から作った仕訳は、もう一度按分しない
            e.c.adjustment_type.is_(None),
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    )
    return [
        ExpenseLine(
            entry_date=date.fromisoformat(r.entry_date),
            account_code=r.account_code,
            partner_id=r.partner_id,
            gross_amount=r.gross_amount if r.side == "DEBIT" else -r.gross_amount,
            tax_category_code=r.tax_category_code,
            tax_date=date.fromisoformat(r.tax_date) if r.tax_date else None,
            tax_rule_set_id=r.tax_rule_set_id,
            invoice_status=r.invoice_status,
        )
        for r in rows
    ]
