"""科目、税区分。"""

from sqlalchemy import Connection, select

from books.store import schema


def tax_side(connection: Connection, code: str) -> str | None:
    """税区分が、売上、仕入などのどの側か。登録していなければ None。"""
    t = schema.tax_category
    return connection.execute(select(t.c.side).where(t.c.code == code)).scalar()
