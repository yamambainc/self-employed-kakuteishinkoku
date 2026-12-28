from typing import Any

from fastapi import APIRouter

from filing.api.deps import (
    CommandsDep,
    DryRun,
    IdempotencyKey,
    ServicesDep,
    Year,
)
from filing.types.closings import ClosingStatus, ImportInput, ImportResult
from filing.usecase import closing_status, closings
from filing.usecase.context import Context

router = APIRouter(tags=["決算の取込"])


@router.get(
    "/filing-years/{year}/closing-status",
    operation_id="getClosingStatus",
    summary="取り込んだ決算と、決算サービスとの照合",
)
def get_status(year: Year, commands: CommandsDep, found: ServicesDep) -> ClosingStatus:
    return closing_status.compare(found, commands.actor, year)


@router.post(
    "/filing-years/{year}/closing-imports",
    operation_id="importClosing",
    summary="決算の取込",
    status_code=201,
    response_model=ImportResult,
)
def import_closing(
    year: Year,
    body: ImportInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    fetched: closings.Fetched | None = None
    if dry_run or not commands.is_replay(idempotency_key):
        commands.rehearse(lambda ctx: closings.check_open(ctx, year))
        fetched = closings.fetch(commands.services.books, year, body)

    def save(ctx: Context) -> ImportResult:
        assert fetched is not None
        return closings.save(ctx, year, fetched)

    return commands.post(idempotency_key, body, save, dry_run=dry_run)
