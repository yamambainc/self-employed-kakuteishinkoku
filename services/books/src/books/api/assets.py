from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from books.api.deps import CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
from books.types.asset_candidates import (
    AssetCandidateList,
    AssetEntry,
    AssetEntryInput,
    AssetReviewInput,
)
from books.types.assets import (
    AssetClassName,
    AssetInput,
    AssetList,
    DepreciationReport,
    DisposalInput,
    FixedAsset,
    OptionList,
    Schedule,
    UnregisteredList,
)
from books.types.values import MAX_AMOUNT, VoidInput
from books.usecase import asset_candidates, asset_disposals, asset_treatments, assets
from books.usecase import depreciation as depreciation_usecase

router = APIRouter(tags=["固定資産"])


@router.get("/fixed-assets", operation_id="listFixedAssets", summary="固定資産の一覧")
def list_assets(ctx: ReadContext) -> AssetList:
    return assets.list_assets(ctx)


@router.get(
    "/fixed-assets/options", operation_id="listTreatments", summary="選べる償却の処理と、その理由"
)
def options(
    ctx: ReadContext,
    asset_class: AssetClassName,
    acquired_on: date,
    service_started_on: date,
    acquisition_amount: Annotated[int, Query(gt=0, le=MAX_AMOUNT)],
    is_rental: bool = False,
    is_short_lived: bool = False,
    asset_id: str | None = None,
) -> OptionList:
    return asset_treatments.options(
        ctx,
        asset_class=asset_class,
        acquired_on=acquired_on,
        service_started_on=service_started_on,
        acquisition_amount=acquisition_amount,
        is_rental=is_rental,
        is_short_lived=is_short_lived,
        asset_id=asset_id,
    )


@router.get(
    "/fixed-assets/unregistered",
    operation_id="listUnregisteredAssets",
    summary="台帳に無い、固定資産の取得",
)
def unregistered(ctx: ReadContext) -> UnregisteredList:
    return assets.unregistered(ctx)


@router.get(
    "/fiscal-years/{year}/asset-candidates",
    operation_id="listAssetCandidates",
    summary="固定資産かを確かめていない、額の大きい経費",
)
def candidates(year: Year, ctx: ReadContext) -> AssetCandidateList:
    return asset_candidates.list_candidates(ctx, year)


@router.post(
    "/journal-entries/{entry_id}/asset-review",
    operation_id="reviewAssetCandidate",
    summary="固定資産でないことの確認",
    status_code=201,
    response_model=AssetCandidateList,
)
def review(
    entry_id: str,
    body: AssetReviewInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: asset_candidates.review(ctx, entry_id, body)
    )


@router.post(
    "/fixed-assets",
    operation_id="createFixedAsset",
    summary="固定資産の登録",
    status_code=201,
    response_model=FixedAsset,
)
def create(body: AssetInput, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: assets.create_asset(ctx, body))


@router.post(
    "/fixed-assets/schedule",
    operation_id="previewFixedAsset",
    summary="登録する前の、償却の予定",
)
def preview(body: AssetInput, commands: CommandsDep) -> Schedule:
    return commands.rehearse(lambda ctx: assets.preview(ctx, body))


@router.post(
    "/fixed-assets/entry",
    operation_id="convertToAssetEntry",
    summary="経費の仕訳を、固定資産の科目に変えた内容",
)
def to_asset(body: AssetEntryInput, ctx: ReadContext) -> AssetEntry:
    return asset_candidates.to_asset(ctx, body)


@router.get("/fixed-assets/{asset_id}", operation_id="getFixedAsset", summary="固定資産の取得")
def get(asset_id: str, ctx: ReadContext) -> FixedAsset:
    return assets.get_asset(ctx, asset_id)


@router.put("/fixed-assets/{asset_id}", operation_id="updateFixedAsset", summary="固定資産の変更")
def update(asset_id: str, body: AssetInput, commands: CommandsDep) -> FixedAsset:
    return commands.write(lambda ctx: assets.update_asset(ctx, asset_id, body))


@router.post(
    "/fixed-assets/{asset_id}/void",
    operation_id="voidFixedAsset",
    summary="誤って登録した固定資産の取り消し",
    response_model=FixedAsset,
)
def void(
    asset_id: str, body: VoidInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: assets.void_asset(ctx, asset_id, body), status=200
    )


@router.post(
    "/fixed-assets/{asset_id}/disposal",
    operation_id="disposeFixedAsset",
    summary="除却、売却、家事への転用",
    status_code=201,
    response_model=FixedAsset,
)
def dispose(
    asset_id: str,
    body: DisposalInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: asset_disposals.dispose(ctx, asset_id, body),
        dry_run=dry_run,
    )


@router.post(
    "/fixed-assets/{asset_id}/disposal/void",
    operation_id="voidFixedAssetDisposal",
    summary="除却、売却、家事への転用の取り消し",
    response_model=FixedAsset,
)
def void_disposal(
    asset_id: str, body: VoidInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: asset_disposals.void_disposal(ctx, asset_id, body),
        status=200,
    )


@router.get(
    "/fiscal-years/{year}/depreciation", operation_id="getDepreciation", summary="償却の計算結果"
)
def depreciation(year: Year, ctx: ReadContext) -> DepreciationReport:
    return depreciation_usecase.report(ctx, year)
