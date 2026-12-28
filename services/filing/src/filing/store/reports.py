"""保存した控えと、e-Tax のデータ。"""

from dataclasses import dataclass

from service_platform.documents import StoredFile
from sqlalchemy import ColumnElement, Connection, select

from filing.store import documents, schema
from filing.types.etax import Kind
from filing.types.reports import Report


def saved_pdfs(connection: Connection, run_id: str) -> dict[Report, str]:
    """確定した計算から保存した控えの、書類ごとの証憑の ID。"""
    g = schema.generated_report
    rows = connection.execute(
        select(g).where(g.c.calculation_run_id == run_id, g.c.format == "PDF")
    )
    return {r.report: r.document_id for r in rows}


def pdf_file(connection: Connection, run_id: str, report: Report) -> StoredFile | None:
    """確定した計算から保存した控え。"""
    g, d = schema.generated_report, schema.document
    row = connection.execute(
        select(d)
        .join(g, g.c.document_id == d.c.id)
        .where(g.c.calculation_run_id == run_id, g.c.report == report, g.c.format == "PDF")
    ).one_or_none()
    return documents.file_of(row) if row else None


@dataclass(frozen=True)
class SavedEtax:
    document_id: str
    file: StoredFile
    procedure_version: str
    created_at: str


def etax_of_run(connection: Connection, run_id: str, kind: Kind) -> SavedEtax | None:
    """確定した計算から保存した、最後の e-Tax のデータ。"""
    return _etax(connection, schema.generated_report.c.calculation_run_id == run_id, kind)


def etax_of_closing(connection: Connection, import_id: str, kind: Kind) -> SavedEtax | None:
    """取り込んだ決算から保存した、最後の e-Tax のデータ。確定の前に作ったものも返す。"""
    return _etax(connection, schema.generated_report.c.closing_import_id == import_id, kind)


def _etax(connection: Connection, source: ColumnElement[bool], kind: Kind) -> SavedEtax | None:
    g, d = schema.generated_report, schema.document
    row = connection.execute(
        select(d, g.c.procedure_version, g.c.created_at.label("made_at"))
        .join(g, g.c.document_id == d.c.id)
        .where(source, g.c.report == kind, g.c.format == "XTX")
        .order_by(g.c.created_at.desc(), g.c.id.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        return None
    return SavedEtax(row.id, documents.file_of(row), row.procedure_version, row.made_at)


def insert_pdf(
    connection: Connection,
    report_id: str,
    year: int,
    report: Report,
    *,
    document_id: str,
    import_id: str,
    run_id: str,
    created_at: str,
) -> None:
    connection.execute(
        schema.generated_report.insert().values(
            id=report_id,
            year=year,
            document_id=document_id,
            report=report,
            format="PDF",
            closing_import_id=import_id,
            calculation_run_id=run_id,
            created_at=created_at,
        )
    )


def insert_etax(
    connection: Connection,
    report_id: str,
    year: int,
    kind: Kind,
    *,
    document_id: str,
    import_id: str,
    run_id: str | None,
    procedure_version: str,
    created_at: str,
) -> None:
    """run_id は、消費税のデータを申告の確定の前に作ったときだけ None にする。"""
    connection.execute(
        schema.generated_report.insert().values(
            id=report_id,
            year=year,
            document_id=document_id,
            report=kind,
            format="XTX",
            closing_import_id=import_id,
            calculation_run_id=run_id,
            procedure_version=procedure_version,
            created_at=created_at,
        )
    )
