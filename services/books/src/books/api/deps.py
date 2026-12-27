"""API の要求から、トランザクションと主体を用意する。"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Path, Query, Request
from service_platform.commands import CommandRunner, actor
from service_platform.paging import DEFAULT_LIMIT, MAX_LIMIT

from books.services import Services
from books.store import schema
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT


def services(request: Request) -> Services:
    found: Services = request.app.state.services
    return found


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


class Commands(CommandRunner[Context]):
    def __init__(self, request: Request, found: ServicesDep, who: ActorDep) -> None:
        super().__init__(
            request,
            database=found.database,
            keys=schema.idempotency_key,
            actor=who,
            context=Context,
        )
        self.services = found


CommandsDep = Annotated[Commands, Depends()]
