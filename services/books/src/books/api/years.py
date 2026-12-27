from typing import Any

from fastapi import APIRouter

from books.api.deps import CommandsDep, IdempotencyKey, ReadContext, Year
from books.usecase import confirmations, opening, years
from books.usecase.context import Context

router = APIRouter(tags=["年分"])


@router.get("/fiscal-years", operation_id="listFiscalYears", summary="年分の一覧")
def list_years(ctx: ReadContext) -> years.FiscalYearList:
    return years.list_years(ctx)


@router.post(
    "/fiscal-years",
    operation_id="createFiscalYear",
    summary="年分の作成",
    status_code=201,
    response_model=years.FiscalYear,
)
def create_year(
    body: years.YearInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: years.create_year(ctx, body))


@router.patch("/fiscal-years/{year}", operation_id="updateFiscalYear", summary="廃業した日の変更")
def update_year(year: Year, body: years.YearPatch, commands: CommandsDep) -> years.FiscalYear:
    return commands.write(lambda ctx: years.update_year(ctx, year, body))


@router.get(
    "/fiscal-years/{year}/settings", operation_id="getFiscalYearSettings", summary="設定の取得"
)
def get_settings(year: Year, ctx: ReadContext) -> years.Settings:
    return years.get_year(ctx, year).settings


@router.put(
    "/fiscal-years/{year}/settings", operation_id="putFiscalYearSettings", summary="設定の変更"
)
def put_settings(year: Year, body: years.Settings, commands: CommandsDep) -> years.FiscalYear:
    def change(ctx: Context) -> years.FiscalYear:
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
def get_opening(year: Year, ctx: ReadContext) -> opening.OpeningBalances:
    return opening.get_opening(ctx, year)


@router.put(
    "/fiscal-years/{year}/opening-balances",
    operation_id="putOpeningBalances",
    summary="最初の年分の期首残高の入力",
)
def put_opening(
    year: Year, body: opening.OpeningInput, commands: CommandsDep
) -> opening.OpeningBalances:
    return commands.write(lambda ctx: opening.put_opening(ctx, year, body))


@router.get(
    "/fiscal-years/{year}/confirmations",
    operation_id="listConfirmations",
    summary="利用者が確かめることと、その答え",
)
def list_confirmations(year: Year, ctx: ReadContext) -> confirmations.ConfirmationList:
    return confirmations.list_confirmations(ctx, year)


@router.post(
    "/fiscal-years/{year}/confirmations",
    operation_id="confirm",
    summary="確認の登録",
    status_code=201,
    response_model=confirmations.ConfirmationList,
)
def confirm(
    year: Year,
    body: confirmations.ConfirmationInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: confirmations.confirm(ctx, year, body))
