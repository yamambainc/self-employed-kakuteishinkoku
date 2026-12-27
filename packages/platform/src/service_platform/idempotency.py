"""同じ要求を 2 回送っても、登録を 1 回にする仕組み。"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import Connection, Table, select

from service_platform.clock import now_utc
from service_platform.database import Database
from service_platform.problems import conflict


@dataclass(frozen=True)
class Stored:
    status: int
    body: str


def fingerprint(*parts: str | bytes) -> str:
    """要求の内容のハッシュ。区切りを含む値でも混ざらないように、長さも入れる。"""
    digest = hashlib.sha256()
    for part in parts:
        data = part.encode() if isinstance(part, str) else part
        digest.update(len(data).to_bytes(8))
        digest.update(data)
    return digest.hexdigest()


def canonical(body: BaseModel | None) -> str:
    if body is None:
        return ""
    return json.dumps(body.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)


def run_once(
    database: Database,
    table: Table,
    *,
    key: str,
    request: str,
    status: int,
    operation: Callable[[Connection], BaseModel],
) -> Stored:
    """操作と、キーと結果の保存を、1 つのトランザクションで行う。"""
    with database.write() as connection:
        row = connection.execute(select(table).where(table.c.key == key)).one_or_none()
        if row is not None:
            if row.fingerprint != request:
                raise conflict(
                    "idempotency_conflict", "同じ Idempotency-Key で、違う内容が送られました"
                )
            return Stored(row.status, row.response_json)
        body = operation(connection).model_dump_json(by_alias=True)
        connection.execute(
            table.insert().values(
                key=key,
                fingerprint=request,
                status=status,
                response_json=body,
                created_at=now_utc(),
            )
        )
        return Stored(status, body)
