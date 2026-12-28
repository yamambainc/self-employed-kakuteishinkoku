"""棚卸資産の調整。"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Connection, select

from books.store import schema
from books.types.consumption_tax import InventoryInput, InventoryItem

_NAMES = set(InventoryItem.model_fields) - {"is_transitional"}


def registered(connection: Connection, year: int) -> list[InventoryItem]:
    """登録した順。"""
    t = schema.inventory_adjustment
    return [
        InventoryItem(**{n: r._mapping[n] for n in _NAMES}, is_transitional=bool(r.is_transitional))
        for r in connection.execute(select(t).where(t.c.year == year).order_by(t.c.id))
    ]


def columns(data: InventoryInput) -> dict[str, Any]:
    """登録する列の値。"""
    return data.model_dump(mode="json") | {"is_transitional": int(data.is_transitional)}


def insert(
    connection: Connection,
    item_id: str,
    year: int,
    values: Mapping[str, Any],
    *,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.inventory_adjustment.insert().values(
            id=item_id, year=year, created_at=created_at, actor=actor, **values
        )
    )


def delete(connection: Connection, year: int, item_id: str) -> bool:
    """あれば消し、消したかを返す。"""
    t = schema.inventory_adjustment
    removed = connection.execute(t.delete().where(t.c.id == item_id, t.c.year == year))
    return removed.rowcount > 0
