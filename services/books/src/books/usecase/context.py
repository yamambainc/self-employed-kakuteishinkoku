"""1 つのトランザクションの中で、操作に渡すもの。"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from service_platform import audit
from sqlalchemy import Connection

from books.store import schema


@dataclass(frozen=True)
class Context:
    connection: Connection
    actor: str

    def audit(
        self,
        table: str,
        row_id: str,
        action: Literal["CREATE", "UPDATE", "VOID"],
        before: Mapping[str, Any] | None,
        after: Mapping[str, Any] | None,
    ) -> None:
        audit.record(
            self.connection,
            schema.audit_log,
            table=table,
            row_id=row_id,
            action=action,
            before=before,
            after=after,
            actor=self.actor,
        )
