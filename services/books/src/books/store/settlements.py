"""消込と、請求への割り当て。"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, select

from books.store import schema
from books.types.settlements import AllocationInput, Settlement


@dataclass(frozen=True)
class StoredSettlement:
    settlement: Settlement
    entry_id: str
    # 割り当てた請求。ID の順
    invoice_ids: list[str]


def find(connection: Connection, settlement_id: str) -> StoredSettlement | None:
    """取り消した消込も返す。"""
    s, a = schema.settlement, schema.settlement_allocation
    row = connection.execute(select(s).where(s.c.id == settlement_id)).one_or_none()
    if row is None:
        return None
    ids = connection.execute(
        select(a.c.invoice_id).where(a.c.settlement_id == settlement_id).order_by(a.c.invoice_id)
    ).scalars()
    return StoredSettlement(
        Settlement(
            id=row.id,
            transaction_id=row.transaction_id,
            settled_on=row.settled_on,
            voided_at=row.voided_at,
        ),
        row.journal_entry_id,
        list(ids),
    )


def insert(
    connection: Connection,
    settlement_id: str,
    allocations: Iterable[AllocationInput],
    *,
    transaction_id: str | None,
    settled_on: date,
    entry_id: str,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.settlement.insert().values(
            id=settlement_id,
            transaction_id=transaction_id,
            settled_on=settled_on.isoformat(),
            journal_entry_id=entry_id,
            created_at=created_at,
            actor=actor,
        )
    )
    for x in allocations:
        connection.execute(
            schema.settlement_allocation.insert().values(
                settlement_id=settlement_id, **x.model_dump()
            )
        )


def void(connection: Connection, settlement_id: str, *, voided_at: str, reason: str) -> None:
    s = schema.settlement
    connection.execute(
        s.update().where(s.c.id == settlement_id).values(voided_at=voided_at, void_reason=reason)
    )
