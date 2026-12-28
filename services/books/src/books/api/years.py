from typing import Any

from fastapi import APIRouter

from books.api.deps import CommandsDep, IdempotencyKey, ReadContext, Year
from books.types.confirmations import ConfirmationInput, ConfirmationList
from books.types.opening import OpeningBalances, OpeningInput
from books.types.years import FiscalYear, FiscalYearList, Settings, YearInput, YearPatch
from books.usecase import confirmations, opening, years
from books.usecase.context import Context

router = APIRouter(tags=["年分"])


@router.get("/fiscal-years", operation_id="listFiscalYears", summary="年分の一覧")
def list_years(ctx: ReadContext) -> FiscalYearList:
    return years.list_years(ctx)


@router.post(
    "/fiscal-years",
    operation_id="createFiscalYear",
    summary="年分の作成",
    status_code=201,
    response_model=FiscalYear,
)
def create_year(body: YearInput, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: years.create_year(ctx, body))


@router.patch("/fiscal-years/{year}", operation_id="updateFiscalYear", summary="廃業した日の変更")
def update_year(year: Year, body: YearPatch, commands: CommandsDep) -> FiscalYear:
    return commands.write(lambda ctx: years.update_year(ctx, year, body))


@router.get(
    "/fiscal-years/{year}/settings", operation_id="getFiscalYearSettings", summary="設定の取得"
)
def get_settings(year: Year, ctx: ReadContext) -> Settings:
    return years.get_year(ctx, year).settings


@router.put(
    "/fiscal-years/{year}/settings", operation_id="putFiscalYearSettings", summary="設定の変更"
)
def put_settings(year: Year, body: Settings, commands: CommandsDep) -> FiscalYear:
    def change(ctx: Context) -> FiscalYear:
        before = years.get_year(ctx, year).settings
        after = years.update_settings(ctx, year, body)
        confirmations.settings_changed(ctx, year, before, after.settings)
        return after

    return commands.write(change)


@router.get(
    "/fiscal-years/{year}/opening-balances",
    operation_id="getOpeningBalances",
    summary="最初の年分の期首残高の取得",
)
def get_opening(year: Year, ctx: ReadContext) -> OpeningBalances:
    return opening.get_opening(ctx, year)


@router.put(
    "/fiscal-years/{year}/opening-balances",
    operation_id="putOpeningBalances",
    summary="最初の年分の期首残高の入力",
)
def put_opening(year: Year, body: OpeningInput, commands: CommandsDep) -> OpeningBalances:
    return commands.write(lambda ctx: opening.put_opening(ctx, year, body))


@router.get(
    "/fiscal-years/{year}/confirmations",
    operation_id="listConfirmations",
    summary="利用者が確かめることと、その答え",
)
def list_confirmations(year: Year, ctx: ReadContext) -> ConfirmationList:
    return confirmations.list_confirmations(ctx, year)


@router.post(
    "/fiscal-years/{year}/confirmations",
    operation_id="confirm",
    summary="確認の登録",
    status_code=201,
    response_model=ConfirmationList,
)
def confirm(
    year: Year,
    body: ConfirmationInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: confirmations.confirm(ctx, year, body))
