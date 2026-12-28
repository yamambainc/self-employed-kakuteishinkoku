"""仕訳ルール。"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Connection, select

from books.store import schema
from books.types.posting_rules import PostingRule


def registered(connection: Connection, *, active_only: bool = False) -> list[PostingRule]:
    """優先する順。"""
    t = schema.posting_rule
    query = select(t).order_by(t.c.priority, t.c.id)
    if active_only:
        query = query.where(t.c.is_active == 1)
    items = []
    for row in connection.execute(query):
        values = dict(row._mapping)
        values |= {"auto_post": bool(row.auto_post), "is_active": bool(row.is_active)}
        items.append(PostingRule.model_validate(values))
    return items


def insert(connection: Connection, rule_id: str, values: Mapping[str, Any]) -> None:
    connection.execute(schema.posting_rule.insert().values(id=rule_id, **values))


def update(connection: Connection, rule_id: str, values: Mapping[str, Any]) -> None:
    t = schema.posting_rule
    connection.execute(t.update().where(t.c.id == rule_id).values(**values))


def is_source_registered(connection: Connection, source_id: str) -> bool:
    """条件に使う取込元が、登録してあるか。"""
    s = schema.import_source
    return connection.execute(select(s.c.id).where(s.c.id == source_id)).first() is not None
