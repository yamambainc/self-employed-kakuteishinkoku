from typing import Annotated, Any

from fastapi import APIRouter, Body

from filing.api.deps import CommandsDep, IdempotencyKey, ReadContext, Year
from filing.types.calculation import Calculation
from filing.types.inputs import FilingInput, InputList
from filing.types.losses import LossInput, LossList
from filing.usecase import calculation, inputs, losses

router = APIRouter(tags=["申告情報と計算"])
InputBody = Annotated[FilingInput, Body()]
INPUTS = "/filing-years/{year}/filing-inputs"


@router.get(INPUTS, operation_id="listFilingInputs", summary="申告情報の一覧")
def list_inputs(year: Year, ctx: ReadContext) -> InputList:
    return inputs.list_inputs(ctx, year)


@router.post(
    INPUTS,
    operation_id="createFilingInput",
    summary="申告情報の登録",
    status_code=201,
    response_model=InputList,
)
def create_input(
    year: Year, body: InputBody, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: inputs.create(ctx, year, body))


@router.put(INPUTS + "/{input_id}", operation_id="replaceFilingInput", summary="申告情報の変更")
def replace_input(year: Year, input_id: str, body: InputBody, commands: CommandsDep) -> InputList:
    return commands.write(lambda ctx: inputs.replace(ctx, year, input_id, body))


@router.delete(
    INPUTS + "/{input_id}", operation_id="deleteFilingInput", summary="申告情報の取り消し"
)
def delete_input(year: Year, input_id: str, commands: CommandsDep) -> InputList:
    return commands.write(lambda ctx: inputs.delete(ctx, year, input_id))


@router.get("/loss-carryovers", operation_id="listLossCarryovers", summary="繰越損失の一覧")
def list_losses(ctx: ReadContext) -> LossList:
    return losses.list_losses(ctx)


@router.post(
    "/loss-carryovers",
    operation_id="createLossCarryover",
    summary="前年までの損失の登録",
    status_code=201,
    response_model=LossList,
)
def create_loss(body: LossInput, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: losses.create(ctx, body))


@router.delete(
    "/loss-carryovers/{loss_id}", operation_id="voidLossCarryover", summary="繰越損失の取り消し"
)
def void_loss(loss_id: str, commands: CommandsDep) -> LossList:
    return commands.write(lambda ctx: losses.void(ctx, loss_id))


@router.get("/filing-years/{year}/calculation", operation_id="getCalculation", summary="税額と根拠")
def calculate(year: Year, ctx: ReadContext) -> Calculation:
    return calculation.calculate(ctx, year)
