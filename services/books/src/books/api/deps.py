"""API の要求から、トランザクションと主体を用意する。"""

import re
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, Header, Path, Query, Request, Response
from pydantic import BaseModel
from service_platform.idempotency import canonical, fingerprint, run_once
from service_platform.problems import Problem
from sqlalchemy import Connection, select

from books.services import Services
from books.store import schema
from books.usecase.context import Context
from books.usecase.paging import DEFAULT_LIMIT, MAX_LIMIT
from books.usecase.values import MAX_AMOUNT

ACTOR = re.compile(r"ui|client:[\w.-]{1,60}", re.ASCII)


def services(request: Request) -> Services:
    found: Services = request.app.state.services
    return found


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


ServicesDep = Annotated[Services, Depends(services)]
ActorDep = Annotated[str, Depends(actor)]
Cursor = Annotated[str | None, Query(max_length=500)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
# SQLite の整数に入る範囲に限る
Amount = Annotated[int | None, Query(ge=0, le=MAX_AMOUNT)]
Year = Annotated[int, Path(ge=1900, le=9999)]
DryRun = Annotated[bool, Query(description="検査と結果だけを返し、何も保存しない")]
IdempotencyKey = Annotated[str, Header(min_length=8, max_length=200)]
PAGE_LIMIT = DEFAULT_LIMIT


def reader(found: ServicesDep, who: ActorDep) -> Iterator[Context]:
    with found.database.read() as connection:
        yield Context(connection, who)


ReadContext = Annotated[Context, Depends(reader)]


class Commands:
    """登録と変更。1 つの要求を 1 つのトランザクションにする。"""

    def __init__(self, request: Request, found: ServicesDep, who: ActorDep) -> None:
        self.services = found
        self.actor = who
        self._request = request

    def context(self, connection: Connection) -> Context:
        return Context(connection, self.actor)

    def write[T](self, operation: Callable[[Context], T]) -> T:
        """PUT、PATCH、DELETE の変更。"""
        with self.services.database.write() as connection:
            return operation(Context(connection, self.actor))

    def rehearse[T](self, operation: Callable[[Context], T]) -> T:
        with self.services.database.rehearse() as connection:
            return operation(Context(connection, self.actor))

    def is_replay(self, key: str) -> bool:
        """同じキーの結果があるか。あれば、ファイルを保管し直さない。"""
        t = schema.idempotency_key
        with self.services.database.read() as connection:
            return connection.execute(select(t.c.key).where(t.c.key == key)).first() is not None

    def post(
        self,
        key: str,
        body: BaseModel | None,
        operation: Callable[[Context], BaseModel],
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
            self.services.database,
            schema.idempotency_key,
            key=key,
            request=fingerprint(
                self._request.method, self._request.url.path, canonical(body), *parts
            ),
            status=status,
            operation=lambda connection: operation(Context(connection, self.actor)),
        )
        return Response(stored.body, status_code=stored.status, media_type="application/json")


CommandsDep = Annotated[Commands, Depends()]
