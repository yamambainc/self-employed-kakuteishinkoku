import logging
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from service_platform import documents as stored
from service_platform.problems import Problem

from filing.api.deps import Commands, CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
from filing.books_client import BooksUnavailable
from filing.types.closings import Status
from filing.types.etax import EtaxCheck, Kind
from filing.types.finalization import (
    FinalizationCheck,
    FinalizeInput,
    FinalizeResult,
    Statuses,
    UnfinalizeInput,
)
from filing.types.reports import EtaxStatus, Report, ReportList, Transcription
from filing.usecase import closings, etax, finalization, reports

logger = logging.getLogger(__name__)
router = APIRouter(tags=["確定と書類"])
STATUS_HEADER = "X-Closing-Status"
Acknowledged = Annotated[Status | None, Query(description="確認した、決算サービスとの照合の結果")]


def _status(commands: Commands, year: int) -> Status:
    with commands.services.database.read() as connection:
        imported = closings.imported(commands.context(connection), year)
    return closings.compare(commands.services.books, year, imported).status


def _statuses(commands: Commands, year: int) -> Statuses:
    """決算サービスへの問い合わせは、トランザクションの外で行う。"""
    with commands.services.database.read() as connection:
        previous = finalization.previous_year(commands.context(connection), year)
    return Statuses(
        current=_status(commands, year),
        previous=_status(commands, previous) if previous else None,
    )


@router.get(
    "/filing-years/{year}/finalization-check",
    operation_id="checkFinalization",
    summary="確定の前の検査",
)
def check(year: Year, commands: CommandsDep) -> FinalizationCheck:
    statuses = _statuses(commands, year)
    with commands.services.database.read() as connection:
        return finalization.check(commands.context(connection), year, statuses)


@router.post(
    "/filing-years/{year}/finalize",
    operation_id="finalizeFiling",
    summary="申告の確定",
    status_code=201,
    response_model=FinalizeResult,
)
def finalize(
    year: Year,
    body: FinalizeInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    if commands.is_replay(idempotency_key):
        statuses = Statuses(current="UNKNOWN", previous=None)
    else:
        statuses = _statuses(commands, year)
        if statuses.current == "UNKNOWN":
            raise BooksUnavailable
    response = commands.post(
        idempotency_key, body, lambda ctx: finalization.finalize(ctx, year, body, statuses)
    )
    _save(commands, year)
    return response


def _save_consumption_tax(commands: Commands, year: int) -> None:
    with commands.services.database.read() as connection:
        if not reports.has_consumption_tax(commands.context(connection), year):
            return
    etax.save(commands.services, commands.actor, year, "consumption-tax")


def _save(commands: Commands, year: int) -> None:
    """控えとバックアップを保存する。失敗しても確定は有効で、画面からやり直せる。"""
    services = commands.services
    for name, save in (
        ("reports", lambda: reports.save(services, commands.actor, year)),
        # スキーマを取り込んでいなければ、ここで止まる。画面が案内する
        ("etax data", lambda: etax.save(services, commands.actor, year, "income-tax")),
        ("consumption tax data", lambda: _save_consumption_tax(commands, year)),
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
    "/filing-years/{year}/unfinalize",
    operation_id="unfinalizeFiling",
    summary="確定の解除",
    response_model=FinalizeResult,
)
def unfinalize(
    year: Year,
    body: UnfinalizeInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: finalization.unfinalize(ctx, year, body), status=200
    )


# 書類


@router.get("/filing-years/{year}/reports", operation_id="listReports", summary="書類の一覧と状態")
def list_reports(year: Year, ctx: ReadContext) -> ReportList:
    return reports.list_reports(ctx, year)


@router.post(
    "/filing-years/{year}/reports",
    operation_id="saveReports",
    summary="確定した書類の保存のやり直し",
    status_code=201,
)
def save_reports(year: Year, commands: CommandsDep) -> ReportList:
    reports.save(commands.services, commands.actor, year)
    with commands.services.database.read() as connection:
        return reports.list_reports(commands.context(connection), year)


def _passable_status(commands: Commands, year: int, acknowledged: Status | None) -> Status:
    """確定した年分なら、もとの決算が今も最新かを確かめる。"""
    status = _status(commands, year)
    with commands.services.database.read() as connection:
        if reports.is_finalized(commands.context(connection), year):
            reports.check_status(status, acknowledged)
    return status


@router.get(
    "/filing-years/{year}/reports/{report}.pdf",
    operation_id="getReportPdf",
    summary="申告の控え",
    response_class=Response,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "headers": {
                STATUS_HEADER: {
                    "description": "決算サービスとの照合の結果",
                    "schema": {"type": "string"},
                }
            },
        }
    },
)
def report_pdf(
    year: Year,
    report: Report,
    commands: CommandsDep,
    acknowledged_closing_status: Acknowledged = None,
) -> Response:
    status = _passable_status(commands, year, acknowledged_closing_status)
    with commands.services.database.read() as connection:
        ctx = commands.context(connection)
        if saved := reports.saved_document(ctx, year, report):
            response: Response = stored.stream(commands.services.store, saved)
        elif reports.is_finalized(ctx, year):
            raise Problem(409, "report_not_saved", "控えを保存できていません。保存し直してください")
        else:
            body, file_name = reports.preview(ctx, year, report, status)
            name = quote(file_name, safe="")
            response = Response(
                body,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f"inline; filename*=UTF-8''{name}",
                    "Cache-Control": "private, no-store",
                },
            )
    response.headers[STATUS_HEADER] = status
    return response


@router.get(
    "/filing-years/{year}/transcription/{report}",
    operation_id="getTranscription",
    summary="転記の一覧",
)
def transcription(
    year: Year,
    report: Report,
    commands: CommandsDep,
    response: Response,
    acknowledged_closing_status: Acknowledged = None,
) -> Transcription:
    status = _passable_status(commands, year, acknowledged_closing_status)
    response.headers[STATUS_HEADER] = status
    with commands.services.database.read() as connection:
        return reports.transcription(commands.context(connection), year, report, status)


# e-Tax のデータ


@router.get(
    "/filing-years/{year}/etax-data/{kind}",
    operation_id="getEtaxData",
    summary="e-Tax のデータ（.xtx）",
    description="dry_run では、ファイルの代わりに、出力の前の検査の結果を返す。",
    response_class=Response,
    responses={
        200: {
            "model": EtaxCheck,
            "content": {etax.MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
            "headers": {
                STATUS_HEADER: {
                    "description": "決算サービスとの照合の結果",
                    "schema": {"type": "string"},
                }
            },
        }
    },
)
def etax_data(
    year: Year,
    kind: Kind,
    commands: CommandsDep,
    dry_run: DryRun = False,
    acknowledged_closing_status: Acknowledged = None,
) -> Response:
    if dry_run:
        with commands.services.database.read() as connection:
            ctx = commands.context(connection)
            checked = etax.check(ctx, commands.services.schema_dir, year, kind)
        return Response(checked.model_dump_json(), media_type="application/json")
    status = _passable_status(commands, year, acknowledged_closing_status)
    with commands.services.database.read() as connection:
        ctx = commands.context(connection)
        etax.require_final(ctx, year, kind, status)
        saved = reports.saved_etax(ctx, year, kind)
        if saved is None:
            raise Problem(409, "report_not_saved", "e-Tax のデータを、まだ保存していません")
        response = stored.stream(commands.services.store, saved)
    response.headers[STATUS_HEADER] = status
    return response


@router.post(
    "/filing-years/{year}/etax-data/{kind}",
    operation_id="saveEtaxData",
    summary="e-Tax のデータの作成と保存",
    description="所得税は申告を確定した年分だけ、消費税は締めた最新の決算があれば作れる。",
    status_code=201,
)
def save_etax_data(year: Year, kind: Kind, commands: CommandsDep) -> EtaxStatus:
    status = _status(commands, year) if kind == "consumption-tax" else None
    etax.save(commands.services, commands.actor, year, kind, status)
    with commands.services.database.read() as connection:
        return reports.etax_status(commands.context(connection), year, kind)
