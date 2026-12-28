"""申告情報。"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import Connection, Row, func, select

from filing.store import schema
from filing.types.inputs import FilingInput

_ADAPTER: TypeAdapter[FilingInput] = TypeAdapter(FilingInput)
# 種類の名前と、内容の JSON。登録する列の値
type Columns = Mapping[str, str]


@dataclass(frozen=True)
class StoredInput:
    id: str
    type: str
    content_json: str

    @property
    def input(self) -> FilingInput:
        return _ADAPTER.validate_json(self.content_json)

    @property
    def columns(self) -> dict[str, str]:
        return {"type": self.type, "content_json": self.content_json}


def registered(connection: Connection, year: int) -> list[StoredInput]:
    """登録した順。"""
    i = schema.filing_input
    rows = connection.execute(select(i).where(i.c.year == year).order_by(i.c.id))
    return [_input(r) for r in rows]


def find(connection: Connection, year: int, input_id: str) -> StoredInput | None:
    i = schema.filing_input
    row = connection.execute(select(i).where(i.c.id == input_id, i.c.year == year)).one_or_none()
    return _input(row) if row else None


def _input(row: Row[Any]) -> StoredInput:
    return StoredInput(row.id, row.type, row.content_json)


def is_registered(connection: Connection, input_id: str) -> bool:
    i = schema.filing_input
    return connection.execute(select(i.c.id).where(i.c.id == input_id)).first() is not None


def is_single(input_type: str) -> bool:
    """年分に 1 つだけ登録できる種類か。"""
    return input_type in schema.SINGLE_TYPES


def is_heading_changed(connection: Connection, since: str) -> bool:
    """申告する人か事業の情報を、since の後に変えたか。どの年分の変更も数える。"""
    a = schema.audit_log
    kind = func.json_extract(func.coalesce(a.c.after_json, a.c.before_json), "$.type")
    found = (
        select(a.c.id)
        .where(
            a.c.table_name == "filing_input",
            a.c.occurred_at > since,
            kind.in_(("TAXPAYER", "BUSINESS")),
        )
        .limit(1)
    )
    return connection.execute(found).first() is not None


def columns(data: FilingInput) -> dict[str, str]:
    """登録する列の値。"""
    return _columns(data.type, data.model_dump(mode="json"))


def _columns(input_type: str, content: Mapping[str, Any]) -> dict[str, str]:
    return {"type": input_type, "content_json": json.dumps(content, ensure_ascii=False)}


def insert(
    connection: Connection,
    input_id: str,
    year: int,
    values: Columns,
    *,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.filing_input.insert().values(
            id=input_id, year=year, created_at=created_at, actor=actor, **values
        )
    )


def update(connection: Connection, input_id: str, values: Columns) -> None:
    i = schema.filing_input
    connection.execute(i.update().where(i.c.id == input_id).values(**values))


def delete(connection: Connection, input_id: str) -> None:
    i = schema.filing_input
    connection.execute(i.delete().where(i.c.id == input_id))
