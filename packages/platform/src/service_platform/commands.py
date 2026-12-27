"""API の要求を、主体と 1 つのトランザクションに結び付ける。どのサービスも使う。"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Literal

from fastapi import Header, Request, Response
from pydantic import BaseModel
from sqlalchemy import Connection, Table, select

from service_platform import audit
from service_platform.database import Database
from service_platform.idempotency import canonical, fingerprint, run_once
from service_platform.problems import Problem

ACTOR = re.compile(r"ui|client:[\w.-]{1,60}", re.ASCII)


def actor(x_actor: Annotated[str | None, Header()] = None) -> str:
    if x_actor is None:
        return "client:unknown"
    if not ACTOR.fullmatch(x_actor):
        raise Problem(
            400,
            "invalid_request",
            "X-Actor は ui か client:<名前> にしてください",
            [("/X-Actor", "不正な値です")],
        )
    return x_actor


@dataclass(frozen=True)
class ActorContext:
    """1 つのトランザクションの中で、操作に渡すもの。"""

    connection: Connection
    actor: str

    # サービスごとの、変更の履歴のテーブル
    audit_log: ClassVar[Table]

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
            self.audit_log,
            table=table,
            row_id=row_id,
            action=action,
            before=before,
            after=after,
            actor=self.actor,
        )


class CommandRunner[C: ActorContext]:
    """登録と変更。1 つの要求を 1 つのトランザクションにする。"""

    def __init__(
        self,
        request: Request,
        *,
        database: Database,
        keys: Table,
        actor: str,
        context: Callable[[Connection, str], C],
    ) -> None:
        self.actor = actor
        self._request = request
        self._database = database
        self._keys = keys
        self._context = context

    def context(self, connection: Connection) -> C:
        return self._context(connection, self.actor)

    def write[T](self, operation: Callable[[C], T]) -> T:
        """PUT、PATCH、DELETE の変更。"""
        with self._database.write() as connection:
            return operation(self.context(connection))

    def rehearse[T](self, operation: Callable[[C], T]) -> T:
        with self._database.rehearse() as connection:
            return operation(self.context(connection))

    def is_replay(self, key: str) -> bool:
        """同じキーの結果があるか。あれば、ファイルを保管し直さない。"""
        with self._database.read() as connection:
            found = select(self._keys.c.key).where(self._keys.c.key == key)
            return connection.execute(found).first() is not None

    def post(
        self,
        key: str,
        body: BaseModel | None,
        operation: Callable[[C], BaseModel],
        *,
        status: int = 201,
        dry_run: bool = False,
        parts: tuple[str, ...] = (),
    ) -> Any:
        """POST の登録。同じ Idempotency-Key なら、最初の結果を返す。"""
        if dry_run:
            return Response(
                self.rehearse(operation).model_dump_json(by_alias=True),
                status_code=200,
                media_type="application/json",
            )
        stored = run_once(
            self._database,
            self._keys,
            key=key,
            request=fingerprint(
                self._request.method, self._request.url.path, canonical(body), *parts
            ),
            status=status,
            operation=lambda connection: operation(self.context(connection)),
        )
        return Response(stored.body, status_code=stored.status, media_type="application/json")
