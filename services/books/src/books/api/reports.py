from datetime import date
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from service_platform.problems import Problem

from books.api.deps import ReadContext, ServicesDep, Year
from books.types.ledgers import LedgerName
from books.types.reports import AssetTrend, BalanceSheet, IncomeStatement, Ledger
from books.usecase import ledger_files, reports

router = APIRouter(tags=["集計"])

Month = Annotated[str, Query(pattern=r"^(19|20)[0-9]{2}-(0[1-9]|1[0-2])$")]
Adjustments = Annotated[bool, Query(description="決算の仕訳を含める")]


@router.get("/reports/balance-sheet", operation_id="getBalanceSheet", summary="貸借対照表")
def balance_sheet(ctx: ReadContext, day: Annotated[date, Query(alias="date")]) -> BalanceSheet:
    return reports.balance_sheet(ctx, day)


@router.get("/reports/income-statement", operation_id="getIncomeStatement", summary="損益計算書")
def income_statement(
    ctx: ReadContext,
    date_from: Annotated[date, Query(alias="from")],
    date_to: Annotated[date, Query(alias="to")],
    include_adjustments: Adjustments = True,
) -> IncomeStatement:
    return reports.income_statement_of(
        ctx, date_from, date_to, include_adjustments=include_adjustments
    )


@router.get("/reports/asset-trend", operation_id="getAssetTrend", summary="資産推移")
def asset_trend(
    ctx: ReadContext,
    month_from: Annotated[Month, Query(alias="from")],
    month_to: Annotated[Month, Query(alias="to")],
    include_adjustments: Adjustments = True,
) -> AssetTrend:
    return reports.asset_trend(ctx, month_from, month_to, include_adjustments=include_adjustments)


@router.get("/reports/ledger", operation_id="getLedger", summary="総勘定元帳")
def ledger(
    ctx: ReadContext,
    account: str,
    date_from: Annotated[date, Query(alias="from")],
    date_to: Annotated[date, Query(alias="to")],
) -> Ledger:
    return reports.ledger(ctx, account, date_from, date_to)


@router.get(
    "/fiscal-years/{year}/ledgers/{name}",
    operation_id="downloadLedger",
    summary="帳簿の出力",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, "text/csv": {}}}},
)
def download(
    year: Year,
    name: LedgerName,
    ctx: ReadContext,
    found: ServicesDep,
    file_format: Annotated[Literal["pdf", "csv"], Query(alias="format")] = "pdf",
) -> Response:
    """締めた年分では、締めたときに保存したファイルを返す。"""
    is_pdf = file_format == "pdf"
    saved = ledger_files.saved_document(ctx, year, name, file_format)
    if saved is not None:
        file_name = str(saved.file_name)
        try:
            raw = b"".join(found.store.read(str(saved.object_key)))
        except FileNotFoundError as error:
            raise Problem(404, "file_missing", "帳簿のファイルが、保管場所にありません") from error
    else:
        file_name, raw = ledger_files.render(ctx, year, name, file_format)
    return Response(
        raw,
        media_type="application/pdf" if is_pdf else "text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name, safe='')}",
            "Cache-Control": "private, no-store",
        },
    )
