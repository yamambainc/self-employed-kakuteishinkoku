"""決算書の内訳。"""

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Connection, Row, select

from books.store import schema
from books.types.details import Detail, DetailInput, Kind


def registered(connection: Connection, year: int) -> list[Detail]:
    """種類ごとの、金額の大きい順。"""
    t, p = schema.statement_detail, schema.partner
    rows = connection.execute(
        select(t, p.c.name.label("partner_name"))
        .outerjoin(p, p.c.id == t.c.partner_id)
        .where(t.c.year == year)
        .order_by(t.c.kind, t.c.amount.desc(), t.c.id)
    )
    return [_detail(r) for r in rows]


def _detail(row: Row[Any]) -> Detail:
    values = {"kind": row.kind, **json.loads(row.detail_json)}
    if row.partner_id:
        values["partner_id"] = row.partner_id
    return Detail(id=row.id, partner_name=row.partner_name, detail=values)


def find(connection: Connection, year: int, detail_id: str) -> dict[str, Any] | None:
    """登録した列の値。"""
    t = schema.statement_detail
    row = connection.execute(select(t).where(t.c.id == detail_id, t.c.year == year)).one_or_none()
    return dict(row._mapping) if row else None


def has_kind(connection: Connection, year: int, kind: Kind) -> bool:
    t = schema.statement_detail
    found = select(t.c.id).where(t.c.year == year, t.c.kind == kind)
    return connection.execute(found).first() is not None


def columns(data: DetailInput, *, amount: int, expense_amount: int) -> dict[str, Any]:
    """登録する列の値。amount は年間の額、expense_amount は必要経費に入れる額。"""
    return {
        "kind": data.kind,
        "partner_id": getattr(data, "partner_id", None),
        "amount": amount,
        "expense_amount": expense_amount,
        "detail_json": json.dumps(
            data.model_dump(mode="json", exclude={"kind", "partner_id"}), ensure_ascii=False
        ),
    }


def insert(
    connection: Connection,
    detail_id: str,
    year: int,
    values: Mapping[str, Any],
    *,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.statement_detail.insert().values(
            id=detail_id, year=year, created_at=created_at, actor=actor, **values
        )
    )


def update(connection: Connection, detail_id: str, values: Mapping[str, Any]) -> None:
    t = schema.statement_detail
    connection.execute(t.update().where(t.c.id == detail_id).values(**values))


def delete(connection: Connection, detail_id: str) -> None:
    t = schema.statement_detail
    connection.execute(t.delete().where(t.c.id == detail_id))
