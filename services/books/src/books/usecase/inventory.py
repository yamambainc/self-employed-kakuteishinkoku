"""棚卸資産の調整。"""

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import not_found, unprocessable

from books.store import inventory as store
from books.types.consumption_tax import (
    InventoryInput,
    InventoryList,
)
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed


def list_items(ctx: Context, year: int) -> InventoryList:
    return InventoryList(items=store.registered(ctx.connection, year))


def create(ctx: Context, year: int, data: InventoryInput) -> InventoryList:
    fiscal_year = get_year(ctx, year)
    if fiscal_year.state == "CLOSED":
        raise year_closed(year)
    s = fiscal_year.settings
    if s.consumption_tax_method != "STANDARD" or s.consumption_tax_special_code:
        raise unprocessable(
            "not_allowed_by_setting", "棚卸資産の調整は、本則課税の年分だけで使います"
        )
    values = store.columns(data)
    item_id = new_id()
    store.insert(ctx.connection, item_id, year, values, created_at=now_utc(), actor=ctx.actor)
    ctx.audit("inventory_adjustment", item_id, "CREATE", None, values)
    return list_items(ctx, year)


def delete(ctx: Context, year: int, item_id: str) -> InventoryList:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    if not store.delete(ctx.connection, year, item_id):
        raise not_found("棚卸資産の調整")
    ctx.audit("inventory_adjustment", item_id, "VOID", None, None)
    return list_items(ctx, year)
