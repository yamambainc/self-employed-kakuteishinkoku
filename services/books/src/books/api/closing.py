import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Response

from books.api.deps import (
    Commands,
    CommandsDep,
    DryRun,
    IdempotencyKey,
    ReadContext,
    ServicesDep,
    Year,
)
from books.types.closing import (
    CloseInput,
    CloseResult,
    ClosingCheck,
    ReopenInput,
    ReopenResult,
    SettingsCheck,
    SnapshotInfo,
    SnapshotList,
    TrialSnapshot,
)
from books.types.details import DetailInput, DetailList
from books.types.sources import StatementGapList
from books.usecase import closing, details, integrity, ledger_files, snapshots

logger = logging.getLogger(__name__)
router = APIRouter(tags=["締め"])

JSON = "application/json"
DetailBody = Annotated[DetailInput, Body()]


# 年分の設定の検査


@router.get(
    "/fiscal-years/{year}/settings-check",
    operation_id="checkFiscalYearSettings",
    summary="年分の設定と合わないものの検査",
)
def check_settings(year: Year, ctx: ReadContext) -> SettingsCheck:
    return closing.check_settings(ctx, year)


@router.get(
    "/fiscal-years/{year}/statement-gaps",
    operation_id="listStatementGaps",
    summary="年分の中の、明細の無い期間",
)
def list_gaps(year: Year, ctx: ReadContext) -> StatementGapList:
    return closing.statement_gaps(ctx, year)


# 決算書の内訳


@router.get(
    "/fiscal-years/{year}/statement-details",
    operation_id="listStatementDetails",
    summary="決算書の内訳と、科目の残高との検査",
)
def list_details(year: Year, ctx: ReadContext) -> DetailList:
    return details.list_details(ctx, year)


@router.post(
    "/fiscal-years/{year}/statement-details",
    operation_id="createStatementDetail",
    summary="内訳の登録",
    status_code=201,
    response_model=DetailList,
)
def create_detail(
    year: Year, body: DetailBody, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: details.create(ctx, year, body))


@router.put(
    "/fiscal-years/{year}/statement-details/{detail_id}",
    operation_id="replaceStatementDetail",
    summary="内訳の変更",
)
def replace_detail(
    year: Year, detail_id: str, body: DetailBody, commands: CommandsDep
) -> DetailList:
    return commands.write(lambda ctx: details.replace(ctx, year, detail_id, body))


@router.delete(
    "/fiscal-years/{year}/statement-details/{detail_id}",
    operation_id="deleteStatementDetail",
    summary="内訳の削除",
)
def delete_detail(year: Year, detail_id: str, commands: CommandsDep) -> DetailList:
    return commands.write(lambda ctx: details.delete(ctx, year, detail_id))


# 締め


@router.get(
    "/fiscal-years/{year}/closing-check",
    operation_id="checkClosing",
    summary="締めの前の検査",
)
def check(year: Year, ctx: ReadContext, found: ServicesDep) -> ClosingCheck:
    return closing.check(ctx, year, lambda: integrity.missing_files(ctx, found.store.keys))


@router.post(
    "/fiscal-years/{year}/close",
    operation_id="closeFiscalYear",
    summary="締め",
    status_code=201,
    response_model=CloseResult,
)
def close(
    year: Year,
    body: CloseInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    response = commands.post(
        idempotency_key, body, lambda ctx: snapshots.close(ctx, year), dry_run=dry_run
    )
    if not dry_run:
        _save(commands, year)
    return response


def _save(commands: Commands, year: int) -> None:
    """帳簿とバックアップを保存する。失敗しても締めは有効で、画面からやり直せる。"""
    services = commands.services
    for name, save in (
        (
            "ledgers",
            lambda: ledger_files.save(services.database, services.store, commands.actor, year),
        ),
        (
            "backup",
            lambda: services.backups.create(
                services.database.path, services.store, services.backups.unused_name()
            ),
        ),
    ):
        try:
            save()
        except Exception as error:
            logger.warning("%s are not saved: %s", name, type(error).__name__)


@router.post(
    "/fiscal-years/{year}/closing-files",
    operation_id="saveClosingFiles",
    summary="締めた帳簿の保存のやり直し",
    status_code=201,
)
def save_files(year: Year, commands: CommandsDep) -> SnapshotList:
    services = commands.services
    ledger_files.save(services.database, services.store, commands.actor, year)
    with commands.services.database.read() as connection:
        return snapshots.list_snapshots(commands.context(connection), year)


@router.post(
    "/fiscal-years/{year}/reopen",
    operation_id="reopenFiscalYear",
    summary="締めの解除",
    response_model=ReopenResult,
)
def reopen(
    year: Year,
    body: ReopenInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    dry_run: DryRun = False,
) -> Any:
    return commands.post(
        idempotency_key,
        body,
        lambda ctx: snapshots.reopen(ctx, year, body),
        status=200,
        dry_run=dry_run,
    )


# 決算スナップショット


@router.get(
    "/fiscal-years/{year}/snapshots",
    operation_id="listSnapshots",
    summary="確定した決算の版の一覧",
)
def list_snapshots(year: Year, ctx: ReadContext) -> SnapshotList:
    return snapshots.list_snapshots(ctx, year)


@router.get(
    "/fiscal-years/{year}/snapshots/current",
    operation_id="getCurrentSnapshot",
    summary="現在の版",
)
def current_snapshot(year: Year, ctx: ReadContext) -> SnapshotInfo:
    return snapshots.current_snapshot(ctx, year)


@router.get(
    "/fiscal-years/{year}/trial-snapshot",
    operation_id="getTrialSnapshot",
    summary="今の帳簿から作った試算",
)
def trial_snapshot(year: Year, commands: CommandsDep) -> TrialSnapshot:
    return commands.rehearse(lambda ctx: snapshots.trial(ctx, year))[0]


_CONTENT: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "決算の内容。形は closing_contract に従う",
        "content": {JSON: {"schema": {"type": "object"}}},
        "headers": {
            "X-Content-SHA256": {"description": "内容のハッシュ", "schema": {"type": "string"}}
        },
    }
}


@router.get(
    "/fiscal-years/{year}/trial-snapshot/content",
    operation_id="getTrialSnapshotContent",
    summary="試算の内容",
    response_class=Response,
    responses=_CONTENT,
)
def trial_content(year: Year, commands: CommandsDep) -> Response:
    info, raw = commands.rehearse(lambda ctx: snapshots.trial(ctx, year))
    return _raw(raw, info.content_sha256)


@router.get("/snapshots/{snapshot_id}", operation_id="getSnapshot", summary="指定した版の情報")
def snapshot(snapshot_id: str, ctx: ReadContext) -> SnapshotInfo:
    return snapshots.get_snapshot(ctx, snapshot_id)


@router.get(
    "/snapshots/{snapshot_id}/content",
    operation_id="getSnapshotContent",
    summary="指定した版の内容",
    response_class=Response,
    responses=_CONTENT,
)
def snapshot_content(snapshot_id: str, ctx: ReadContext) -> Response:
    info = snapshots.get_snapshot(ctx, snapshot_id)
    return _raw(snapshots.get_content(ctx, snapshot_id), info.content_sha256)


def _raw(raw: bytes, digest: str) -> Response:
    return Response(
        raw,
        media_type=JSON,
        headers={"X-Content-SHA256": digest, "Cache-Control": "private, no-store"},
    )
