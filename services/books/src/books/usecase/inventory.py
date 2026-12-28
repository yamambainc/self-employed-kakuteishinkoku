"""棚卸資産の調整。"""

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import not_found, unprocessable
from sqlalchemy import select

from books.store import schema
from books.types.consumption_tax import (
    InventoryInput,
    InventoryItem,
    InventoryList,
)
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed


def list_items(ctx: Context, year: int) -> InventoryList:
    t = schema.inventory_adjustment
    names = set(InventoryItem.model_fields) - {"is_transitional"}
    return InventoryList(
        items=[
            InventoryItem(
                **{n: r._mapping[n] for n in names}, is_transitional=bool(r.is_transitional)
            )
            for r in ctx.connection.execute(select(t).where(t.c.year == year).order_by(t.c.id))
        ]
    )


def create(ctx: Context, year: int, data: InventoryInput) -> InventoryList:
    fiscal_year = get_year(ctx, year)
    if fiscal_year.state == "CLOSED":
        raise year_closed(year)
    s = fiscal_year.settings
    if s.consumption_tax_method != "STANDARD" or s.consumption_tax_special_code:
        raise unprocessable(
            "not_allowed_by_setting", "棚卸資産の調整は、本則課税の年分だけで使います"
        )
    values = data.model_dump(mode="json") | {"is_transitional": int(data.is_transitional)}
    item_id = new_id()
    ctx.connection.execute(
        schema.inventory_adjustment.insert().values(
            id=item_id, year=year, created_at=now_utc(), actor=ctx.actor, **values
        )
    )
    ctx.audit("inventory_adjustment", item_id, "CREATE", None, values)
    return list_items(ctx, year)


def delete(ctx: Context, year: int, item_id: str) -> InventoryList:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    t = schema.inventory_adjustment
    removed = ctx.connection.execute(t.delete().where(t.c.id == item_id, t.c.year == year))
    if removed.rowcount == 0:
        raise not_found("棚卸資産の調整")
    ctx.audit("inventory_adjustment", item_id, "VOID", None, None)
    return list_items(ctx, year)
