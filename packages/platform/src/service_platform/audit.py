"""変更の履歴。"""

import json
from collections.abc import Mapping
from typing import Any, Literal

from sqlalchemy import Connection, Table

from service_platform.clock import now_utc
from service_platform.ids import new_id


def record(
    connection: Connection,
    audit_log: Table,
    *,
    table: str,
    row_id: str,
    action: Literal["CREATE", "UPDATE", "VOID"],
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    actor: str,
) -> None:
    connection.execute(
        audit_log.insert().values(
            id=new_id(),
            table_name=table,
            row_id=row_id,
            action=action,
            before_json=_dump(before),
            after_json=_dump(after),
            actor=actor,
            occurred_at=now_utc(),
        )
    )


def _dump(value: Mapping[str, Any] | None) -> str | None:
    if value is None:
        return None
    return json.dumps(dict(value), ensure_ascii=False, sort_keys=True)
