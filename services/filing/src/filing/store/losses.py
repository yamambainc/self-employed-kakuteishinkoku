"""繰越損失と、差し引いた記録。取り消したものは、どの関数も除く。"""

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import ColumnElement, Connection, Row, func, select

from filing.store import schema
from filing.types.losses import Kind


@dataclass(frozen=True)
class StoredLoss:
    id: str
    origin_year: int
    kind: Kind
    origin_return_type: Literal["BLUE", "WHITE"]
    # 生じたときの額
    amount: int
    source: Literal["CALCULATED", "ENTERED"]


def registered(connection: Connection) -> list[StoredLoss]:
    """生じた年分の古い順。"""
    x = schema.loss_carryover
    rows = connection.execute(
        select(x).where(x.c.voided_at.is_(None)).order_by(x.c.origin_year, x.c.kind)
    )
    return [_loss(r) for r in rows]


def find(connection: Connection, loss_id: str) -> StoredLoss | None:
    x = schema.loss_carryover
    row = connection.execute(
        select(x).where(x.c.id == loss_id, x.c.voided_at.is_(None))
    ).one_or_none()
    return _loss(row) if row else None


def _loss(row: Row[Any]) -> StoredLoss:
    return StoredLoss(
        id=row.id,
        origin_year=row.origin_year,
        kind=row.kind,
        origin_return_type=row.origin_return_type,
        amount=row.amount,
        source=row.source,
    )


def used_amounts(connection: Connection, before: int | None = None) -> dict[str, int]:
    """損失の ID ごとの、差し引いた額。before があれば、それより前の年分で差し引いた額。"""
    u = schema.loss_carryover_usage
    where: list[ColumnElement[bool]] = [u.c.voided_at.is_(None)]
    if before is not None:
        where.append(u.c.used_year < before)
    return {
        r.loss_carryover_id: r.amount
        for r in connection.execute(
            select(u.c.loss_carryover_id, func.sum(u.c.amount).label("amount"))
            .where(*where)
            .group_by(u.c.loss_carryover_id)
        )
    }


def insert(
    connection: Connection,
    loss_id: str,
    *,
    origin_year: int,
    kind: Kind,
    origin_return_type: Literal["BLUE", "WHITE"],
    amount: int,
    created_at: str,
    actor: str,
    run_id: str | None = None,
) -> None:
    """run_id は、申告の確定の計算で生じた損失だけに渡す。"""
    connection.execute(
        schema.loss_carryover.insert().values(
            id=loss_id,
            origin_year=origin_year,
            kind=kind,
            origin_return_type=origin_return_type,
            amount=amount,
            source="CALCULATED" if run_id else "ENTERED",
            calculation_run_id=run_id,
            created_at=created_at,
            actor=actor,
        )
    )


def void(connection: Connection, loss_id: str, voided_at: str) -> None:
    x = schema.loss_carryover
    connection.execute(x.update().where(x.c.id == loss_id).values(voided_at=voided_at))


def insert_usage(
    connection: Connection, usage_id: str, loss_id: str, *, year: int, amount: int, run_id: str
) -> None:
    connection.execute(
        schema.loss_carryover_usage.insert().values(
            id=usage_id,
            loss_carryover_id=loss_id,
            used_year=year,
            amount=amount,
            calculation_run_id=run_id,
        )
    )


def void_run(connection: Connection, run_id: str, voided_at: str) -> None:
    """申告の確定で残した、差し引いた記録と、生じた損失を取り消す。"""
    for t in (schema.loss_carryover_usage, schema.loss_carryover):
        connection.execute(
            t.update()
            .where(t.c.calculation_run_id == run_id, t.c.voided_at.is_(None))
            .values(voided_at=voided_at)
        )
