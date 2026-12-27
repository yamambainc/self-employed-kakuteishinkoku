from typing import Any, Literal

from fastapi import APIRouter

from books.api.deps import CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
from books.usecase import adjustments, apportionment, assets

router = APIRouter(tags=["決算の仕訳"])

Kind = Literal["depreciation", "apportionment"]
_PLANS = {"depreciation": assets.plan, "apportionment": apportionment.plan}
_APPLY = {"depreciation": assets.apply, "apportionment": apportionment.apply}


@router.get(
    "/apportionment-rules", operation_id="listApportionmentRules", summary="按分の割合の一覧"
)
def list_rules(ctx: ReadContext) -> apportionment.ApportionmentRuleList:
    return apportionment.list_rules(ctx)


@router.post(
    "/apportionment-rules",
    operation_id="createApportionmentRule",
    summary="按分の割合の登録",
    status_code=201,
    response_model=apportionment.ApportionmentRule,
)
def create_rule(
    body: apportionment.ApportionmentRuleInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: apportionment.create_rule(ctx, body))


@router.patch(
    "/apportionment-rules/{rule_id}",
    operation_id="updateApportionmentRule",
    summary="按分の割合の変更",
)
def update_rule(
    rule_id: str, body: apportionment.ApportionmentRulePatch, commands: CommandsDep
) -> apportionment.ApportionmentRule:
    return commands.write(lambda ctx: apportionment.update_rule(ctx, rule_id, body))


@router.get(
    "/fiscal-years/{year}/adjustments/{kind}",
    operation_id="getAdjustment",
    summary="決算の仕訳の計算と、登録の状態",
)
def get_plan(year: Year, kind: Kind, ctx: ReadContext) -> adjustments.AdjustmentPlan:
    return _PLANS[kind](ctx, year)


@router.post(
    "/fiscal-years/{year}/adjustments/{kind}",
    operation_id="applyAdjustment",
    summary="決算の仕訳の登録と作り直し",
    status_code=201,
    response_model=adjustments.AdjustmentPlan,
)
def apply(
    year: Year,
    kind: Kind,
    body: adjustments.ApplyInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: _APPLY[kind](ctx, year, body), dry_run=dry_run
    )
