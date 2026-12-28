from typing import Any

from fastapi import APIRouter

from filing.api.deps import CommandsDep, IdempotencyKey, ReadContext, Year
from filing.types.confirmations import ConfirmationInput, ConfirmationList
from filing.types.years import FilingYear, FilingYearList, YearInput, YearSettings
from filing.usecase import calculation, confirmations, year_settings, years
from filing.usecase.context import Context

router = APIRouter(tags=["年分"])


@router.get("/filing-years", operation_id="listFilingYears", summary="年分の一覧")
def list_years(ctx: ReadContext) -> FilingYearList:
    return years.list_years(ctx)


@router.post(
    "/filing-years",
    operation_id="createFilingYear",
    summary="年分の作成",
    status_code=201,
    response_model=FilingYear,
)
def create_year(body: YearInput, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: years.create_year(ctx, body))


@router.get("/filing-years/{year}", operation_id="getFilingYear", summary="年分の取得")
def get_year(year: Year, ctx: ReadContext) -> FilingYear:
    return years.get_year(ctx, year)


@router.get(
    "/filing-years/{year}/settings", operation_id="getFilingYearSettings", summary="設定の取得"
)
def get_settings(year: Year, ctx: ReadContext) -> YearSettings:
    return years.get_year(ctx, year).settings


@router.put(
    "/filing-years/{year}/settings", operation_id="putFilingYearSettings", summary="設定の変更"
)
def put_settings(year: Year, body: YearSettings, commands: CommandsDep) -> FilingYear:
    return commands.write(lambda ctx: year_settings.update_settings(ctx, year, body))


@router.get(
    "/filing-years/{year}/confirmations",
    operation_id="listFilingConfirmations",
    summary="利用者が答える確認の一覧",
)
def list_confirmations(year: Year, ctx: ReadContext) -> ConfirmationList:
    return calculation.confirmations_of(ctx, year)


@router.post(
    "/filing-years/{year}/confirmations",
    operation_id="answerFilingConfirmation",
    summary="確認の登録",
    status_code=201,
    response_model=ConfirmationList,
)
def answer(
    year: Year,
    body: ConfirmationInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    def confirm(ctx: Context) -> ConfirmationList:
        confirmations.confirm(ctx, year, body)
        return calculation.confirmations_of(ctx, year)

    return commands.post(idempotency_key, body, confirm)
