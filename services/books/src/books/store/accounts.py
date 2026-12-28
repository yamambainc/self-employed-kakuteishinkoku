"""科目、税区分。"""

from collections.abc import Mapping
from typing import Any

from closing_contract import REPORT_LINES, Category
from sqlalchemy import Connection, Row, func, select

from books.domain.chart import HINTS
from books.domain.chart import Account as InitialAccount
from books.domain.chart import TaxCategory as InitialTaxCategory
from books.store import schema
from books.types.accounts import Account, AccountInput, ReadOnlyRole, TaxCategory

# 科目


def registered(connection: Connection) -> list[Account]:
    """使わない科目も含む、すべての科目。並べる順。"""
    t = schema.account
    rows = connection.execute(select(t).order_by(t.c.sort_order, t.c.code))
    return [_account(r) for r in rows]


def find(connection: Connection, code: str) -> Account | None:
    t = schema.account
    row = connection.execute(select(t).where(t.c.code == code)).one_or_none()
    return _account(row) if row else None


def by_role(connection: Connection, role: ReadOnlyRole) -> Account:
    """自動で作る仕訳が使う科目。初期の科目にあるので、必ず 1 つある。"""
    t = schema.account
    return _account(connection.execute(select(t).where(t.c.system_role == role)).one())


def _account(row: Row[Any]) -> Account:
    hint = HINTS.get(row.code)
    return Account(
        code=row.code,
        name=row.name,
        category=row.category,
        report_line=row.report_line,
        report_line_name=REPORT_LINES[row.report_line].name,
        default_tax_category=row.default_tax_category,
        system_role=row.system_role,
        is_active=bool(row.is_active),
        example=hint.example if hint else None,
        is_common=hint is not None and hint.is_common,
        tax_note=hint.tax_note if hint else None,
    )


def has_source(connection: Connection, code: str) -> bool:
    """明細を取り込む口座やカードの科目か。"""
    i = schema.import_source
    found = select(i.c.id).where(i.c.ledger_account_code == code)
    return connection.execute(found).first() is not None


def is_name_used(connection: Connection, name: str, except_code: str | None = None) -> bool:
    t = schema.account
    same = select(t.c.code).where(t.c.name == name, t.c.code.is_distinct_from(except_code))
    return connection.execute(same).first() is not None


def insert(connection: Connection, data: AccountInput, category: Category) -> dict[str, Any]:
    """同じ区分の、最後の科目の次に並べる。登録した列の値を返す。"""
    t = schema.account
    last = select(func.max(t.c.sort_order)).where(t.c.category == category)
    values = {
        **data.model_dump(),
        "category": category,
        "is_active": 1,
        "sort_order": (connection.execute(last).scalar() or 0) + 1,
    }
    connection.execute(t.insert().values(**values))
    return values


def insert_initial(
    connection: Connection, account: InitialAccount, *, name: str, sort_order: int
) -> None:
    connection.execute(
        schema.account.insert().values(
            **{**account._asdict(), "name": name},
            category=account.category,
            is_active=1,
            sort_order=sort_order,
        )
    )


def update(connection: Connection, code: str, values: Mapping[str, Any]) -> None:
    t = schema.account
    connection.execute(t.update().where(t.c.code == code).values(**values))


# 税区分


def tax_categories(connection: Connection) -> list[TaxCategory]:
    t = schema.tax_category
    return [
        TaxCategory.model_validate({n: r._mapping[n] for n in TaxCategory.model_fields})
        for r in connection.execute(select(t).order_by(t.c.sort_order))
    ]


def find_tax_category(connection: Connection, code: str) -> TaxCategory | None:
    return next((t for t in tax_categories(connection) if t.code == code), None)


def insert_initial_tax_category(
    connection: Connection, category: InitialTaxCategory, sort_order: int
) -> None:
    connection.execute(
        schema.tax_category.insert().values(**category._asdict(), sort_order=sort_order)
    )
