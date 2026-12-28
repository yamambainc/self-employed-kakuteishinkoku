from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from service_platform import documents as stored
from service_platform.problems import Problem

from filing.api.deps import CommandsDep, DryRun, IdempotencyKey, ReadContext, Year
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
from filing.usecase import closing_status, etax, filing_files, finalization, reports

router = APIRouter(tags=["確定と書類"])
STATUS_HEADER = "X-Closing-Status"
Acknowledged = Annotated[Status | None, Query(description="確認した、決算サービスとの照合の結果")]


@router.get(
    "/filing-years/{year}/finalization-check",
    operation_id="checkFinalization",
    summary="確定の前の検査",
)
def check(year: Year, commands: CommandsDep) -> FinalizationCheck:
    statuses = closing_status.for_check(commands.services, commands.actor, year)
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
        statuses = closing_status.for_finalizing(commands.services, commands.actor, year)
    response = commands.post(
        idempotency_key, body, lambda ctx: finalization.finalize(ctx, year, body, statuses)
    )
    filing_files.save(commands.services, commands.actor, year)
    return response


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
    status = closing_status.for_report(
        commands.services, commands.actor, year, acknowledged_closing_status
    )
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
    status = closing_status.for_report(
        commands.services, commands.actor, year, acknowledged_closing_status
    )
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
    status = closing_status.for_report(
        commands.services, commands.actor, year, acknowledged_closing_status
    )
    with commands.services.database.read() as connection:
        ctx = commands.context(connection)
        etax.require_final(ctx, year, kind, status)
        saved = reports.saved_etax(ctx, year, kind)
        if saved is None:
            raise Problem(409, "report_not_saved", "e-Tax のデータを、まだ保存していません")
        response = stored.stream(commands.services.store, saved.file)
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
    status = (
        closing_status.compare(commands.services, commands.actor, year).status
        if kind == "consumption-tax"
        else None
    )
    etax.save(commands.services, commands.actor, year, kind, status)
    with commands.services.database.read() as connection:
        return reports.etax_status(commands.context(connection), year, kind)
