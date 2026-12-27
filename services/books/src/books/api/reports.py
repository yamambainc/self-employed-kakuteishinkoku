from datetime import date
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Response
from service_platform import sheets

from books.api.deps import ReadContext, Year
from books.usecase import ledgers, reports

router = APIRouter(tags=["集計"])

Month = Annotated[str, Query(pattern=r"^(19|20)[0-9]{2}-(0[1-9]|1[0-2])$")]
Adjustments = Annotated[bool, Query(description="決算の仕訳を含める")]


@router.get("/reports/balance-sheet", operation_id="getBalanceSheet", summary="貸借対照表")
def balance_sheet(
    ctx: ReadContext, day: Annotated[date, Query(alias="date")]
) -> reports.BalanceSheet:
    return reports.balance_sheet(ctx, day)


@router.get("/reports/income-statement", operation_id="getIncomeStatement", summary="損益計算書")
def income_statement(
    ctx: ReadContext,
    date_from: Annotated[date, Query(alias="from")],
    date_to: Annotated[date, Query(alias="to")],
    include_adjustments: Adjustments = True,
) -> reports.IncomeStatement:
    return reports.income_statement_of(
        ctx, date_from, date_to, include_adjustments=include_adjustments
    )


@router.get("/reports/asset-trend", operation_id="getAssetTrend", summary="資産推移")
def asset_trend(
    ctx: ReadContext,
    month_from: Annotated[Month, Query(alias="from")],
    month_to: Annotated[Month, Query(alias="to")],
    include_adjustments: Adjustments = True,
) -> reports.AssetTrend:
    return reports.asset_trend(ctx, month_from, month_to, include_adjustments=include_adjustments)


@router.get("/reports/ledger", operation_id="getLedger", summary="総勘定元帳")
def ledger(
    ctx: ReadContext,
    account: str,
    date_from: Annotated[date, Query(alias="from")],
    date_to: Annotated[date, Query(alias="to")],
) -> reports.Ledger:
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
    name: ledgers.LedgerName,
    ctx: ReadContext,
    file_format: Annotated[Literal["pdf", "csv"], Query(alias="format")] = "pdf",
) -> Response:
    sheet = ledgers.sheet(ctx, year, name)
    file_name = ledgers.file_name(ctx, year, name, file_format)
    is_pdf = file_format == "pdf"
    return Response(
        sheets.to_pdf(sheet) if is_pdf else sheets.to_csv(sheet),
        media_type="application/pdf" if is_pdf else "text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name, safe='')}",
            "Cache-Control": "private, no-store",
        },
    )
