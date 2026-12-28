from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

from books.api.deps import CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
from books.types.adjustments import AdjustmentPlan, ApplyInput
from books.types.apportionment import (
    ApplicableRule,
    ApportionedAmount,
    ApportionmentRule,
    ApportionmentRuleInput,
    ApportionmentRuleList,
    ApportionmentRulePatch,
)
from books.types.consumption_tax import (
    ConsumptionTax,
    InventoryInput,
    InventoryList,
    TaxOptions,
    TaxStatus,
    TaxStatusQuery,
)
from books.types.values import MAX_AMOUNT
from books.usecase import (
    apportionment,
    consumption_tax_report,
    consumption_tax_settlement,
    depreciation,
    inventory,
    tax_liability,
)

router = APIRouter(tags=["決算の仕訳"])

Kind = Literal["depreciation", "apportionment", "consumption-tax"]
_PLANS = {
    "depreciation": depreciation.plan,
    "apportionment": apportionment.plan,
    "consumption-tax": consumption_tax_settlement.plan,
}
_APPLY = {
    "depreciation": depreciation.apply,
    "apportionment": apportionment.apply,
    "consumption-tax": consumption_tax_settlement.apply,
}


@router.get(
    "/apportionment-rules", operation_id="listApportionmentRules", summary="按分の割合の一覧"
)
def list_rules(ctx: ReadContext) -> ApportionmentRuleList:
    return apportionment.list_rules(ctx)


@router.post(
    "/apportionment-rules",
    operation_id="createApportionmentRule",
    summary="按分の割合の登録",
    status_code=201,
    response_model=ApportionmentRule,
)
def create_rule(
    body: ApportionmentRuleInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: apportionment.create_rule(ctx, body))


@router.get(
    "/apportionment-rules/applicable",
    operation_id="findApportionmentRule",
    summary="支払いのときに使う、按分の割合",
)
def applicable_rule(
    ctx: ReadContext,
    account_code: str,
    day: Annotated[date, Query(alias="date")],
    partner_id: str | None = None,
) -> ApplicableRule:
    return apportionment.applicable(ctx, account_code, partner_id, day)


@router.get(
    "/apportionment-rules/{rule_id}/split",
    operation_id="splitByApportionmentRule",
    summary="事業の分と家事の分に分けた額",
)
def split(
    rule_id: str, ctx: ReadContext, amount: Annotated[int, Query(gt=0, le=MAX_AMOUNT)]
) -> ApportionedAmount:
    return apportionment.split(ctx, rule_id, amount)


@router.patch(
    "/apportionment-rules/{rule_id}",
    operation_id="updateApportionmentRule",
    summary="按分の割合の変更",
)
def update_rule(
    rule_id: str, body: ApportionmentRulePatch, commands: CommandsDep
) -> ApportionmentRule:
    return commands.write(lambda ctx: apportionment.update_rule(ctx, rule_id, body))


@router.get(
    "/fiscal-years/{year}/adjustments/{kind}",
    operation_id="getAdjustment",
    summary="決算の仕訳の計算と、登録の状態",
)
def get_plan(year: Year, kind: Kind, ctx: ReadContext) -> AdjustmentPlan:
    return _PLANS[kind](ctx, year)


@router.post(
    "/fiscal-years/{year}/adjustments/{kind}",
    operation_id="applyAdjustment",
    summary="決算の仕訳の登録と作り直し",
    status_code=201,
    response_model=AdjustmentPlan,
)
def apply(
    year: Year,
    kind: Kind,
    body: ApplyInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: _APPLY[kind](ctx, year, body), dry_run=dry_run
    )


# 消費税


@router.get("/tax-options", operation_id="getTaxOptions", summary="その年分に選べる、消費税の特例")
def get_tax_options(ctx: ReadContext, year: Annotated[int, Query(ge=2000, le=2100)]) -> TaxOptions:
    return tax_liability.options(ctx, year)


@router.get(
    "/tax-status",
    operation_id="getTaxStatus",
    summary="答えから求めた納税義務と、それに合う設定",
)
def get_tax_status(ctx: ReadContext, query: Annotated[TaxStatusQuery, Query()]) -> TaxStatus:
    return tax_liability.status(ctx, query)


@router.get(
    "/fiscal-years/{year}/consumption-tax",
    operation_id="getConsumptionTax",
    summary="消費税の計算結果、根拠、方法の比較",
)
def get_consumption_tax(year: Year, ctx: ReadContext) -> ConsumptionTax:
    return consumption_tax_report.report(ctx, year)


@router.get(
    "/fiscal-years/{year}/inventory-adjustments",
    operation_id="listInventoryAdjustments",
    summary="棚卸資産の調整の一覧",
)
def list_inventory(year: Year, ctx: ReadContext) -> InventoryList:
    return inventory.list_items(ctx, year)


@router.post(
    "/fiscal-years/{year}/inventory-adjustments",
    operation_id="createInventoryAdjustment",
    summary="棚卸資産の調整の登録",
    status_code=201,
    response_model=InventoryList,
)
def create_inventory(
    year: Year,
    body: InventoryInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: inventory.create(ctx, year, body))


@router.delete(
    "/fiscal-years/{year}/inventory-adjustments/{item_id}",
    operation_id="deleteInventoryAdjustment",
    summary="棚卸資産の調整の削除",
)
def delete_inventory(year: Year, item_id: str, commands: CommandsDep) -> InventoryList:
    return commands.write(lambda ctx: inventory.delete(ctx, year, item_id))
