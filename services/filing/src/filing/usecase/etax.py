"""e-Tax のデータ（.xtx）の、出力の前の検査と保存。"""

import io
from dataclasses import replace
from pathlib import Path
from typing import Final

from service_platform.clock import now_utc, today_jst
from service_platform.files import receive
from service_platform.ids import new_id
from service_platform.problems import conflict, unprocessable

from filing.etax import conversion, procedures, sources
from filing.etax.conversion import FormVersionError, Made
from filing.etax.procedures import Procedure
from filing.etax.sources import Source
from filing.forms import income_tax as income_tax_fields
from filing.forms.heading import missing_refund_account
from filing.forms.render import fill
from filing.forms.reports import income_tax_reports
from filing.store import documents
from filing.store import reports as store
from filing.types.calculation import Calculated
from filing.types.closings import Status
from filing.types.etax import ClosingForm, EtaxCheck, Kind
from filing.usecase import closings, consumption_tax, reports
from filing.usecase.context import Context
from filing.usecase.resources import Resources
from filing.usecase.years import get_year

MEDIA_TYPE: Final = "application/xml"
INSTALL_COMMAND: Final = "docker compose run --rm filing python -m filing.schemas install"
FILE_NAMES: Final[dict[Kind, str]] = {
    "income-tax": "所得税の申告",
    "consumption-tax": "消費税の申告",
}


def file_name(year: int, kind: Kind) -> str:
    return f"{year}年分_{FILE_NAMES[kind]}.xtx"


def ready(
    root: Path, kind: Kind, year: int, closing_form: ClosingForm | None = None
) -> tuple[Procedure, Path]:
    """使う版の組と、取り込んだスキーマの場所。"""
    procedure = procedures.find(kind, year, today_jst(), closing_form)
    if procedure is None:
        raise conflict(
            "etax_not_supported",
            f"{year} 年分の e-Tax のデータに、まだ対応していません。転記の一覧を使ってください",
        )
    path = procedures.installed(root, procedure)
    if path is None:
        raise conflict(
            "schema_not_installed",
            "e-Tax のスキーマを取り込んでいません。次のコマンドを実行してください",
            command=INSTALL_COMMAND,
        )
    return procedure, path


# 組み立て


def income_tax(calculated: Calculated) -> Source:
    prepared = [
        reports.build(calculated, name, "FINAL")
        for name in income_tax_reports(calculated.closing.return_type)
    ]
    given = calculated.inputs
    is_refund = bool(calculated.result.settlement.refundable)
    values = income_tax_fields.build(calculated)
    return sources.income_tax(
        calculated.year,
        tuple(fill(f, values) for p in prepared for f in p.forms),
        missing=[
            *(name for p in prepared for name in p.rendered.missing),
            *missing_refund_account(given, is_refund=is_refund),
        ],
        given=given,
        is_refund=is_refund,
    )


def consumption_tax_source(found: consumption_tax.Return) -> Source:
    consumption_tax.check_complete(found)
    forms = tuple(fill(f, found.values) for f in found.forms)
    if not sources.has_schedules(forms):
        ids = "、".join(sorted(f.form for f in forms))
        raise unprocessable("verification_failed", f"付表がそろっていません（{ids}）")
    period = found.values["period"]
    return sources.consumption_tax(
        forms,
        period=(period["start"], period["end"]),
        missing=found.rendered.missing,
        given=found.given,
        is_refund=found.is_refund,
        not_made=found.not_made,
    )


def make(source: Source, procedure: Procedure, path: Path) -> Made:
    try:
        return conversion.make(source, procedure, path, today_jst())
    except FormVersionError as error:
        raise conflict(
            "etax_not_supported", f"{error.title}の版が、e-Tax の版と合いません"
        ) from error


def _make(ctx: Context, root: Path, year: int, kind: Kind) -> Made:
    if kind == "income-tax":
        procedure, path = ready(root, kind, year)
        return make(income_tax(reports.checked(ctx, year)[0]), procedure, path)
    found = consumption_tax.load(ctx, year)
    procedure, path = ready(root, kind, year, found.closing_form)
    return make(consumption_tax_source(found), procedure, path)


def check(ctx: Context, root: Path, year: int, kind: Kind) -> EtaxCheck:
    made = _make(ctx, root, year, kind)
    return EtaxCheck(
        file_name=file_name(year, kind),
        procedure_version=made.procedure.version,
        can_export=made.document is not None,
        problems=made.problems,
        empty_fields=made.empty_fields,
        notes=made.notes,
    )


def require_final(ctx: Context, year: int, kind: Kind, status: Status | None) -> None:
    """保存と取り出しができる状態であること。status は、決算サービスとの照合の結果。"""
    if get_year(ctx, year).state == "FINALIZED":
        return
    if kind == "income-tax":
        raise conflict(
            "filing_not_finalized", f"{year} 年分の申告は確定していません。先に確定してください"
        )
    found = closings.active(ctx, year)
    if found is None or found[0].kind != "FINAL" or status not in closings.LATEST:
        raise conflict(
            "closing_not_final", "締めた最新の決算を取り込んでから、データを作ってください"
        )


def save(
    resources: Resources,
    actor: str,
    year: int,
    kind: Kind,
    status: Status | None = None,
) -> None:
    """データを作って保存する。今の版と内容で保存済みなら、何もしない。"""
    with resources.database.read() as connection:
        ctx = Context(connection, actor)
        require_final(ctx, year, kind, status)
        origin = reports.etax_origin(ctx, year, kind)
        if reports.etax_status(ctx, year, kind).is_current:
            return
        made = _make(ctx, resources.schema_dir, year, kind)
    if made.document is None:
        first = made.problems[0]
        raise unprocessable(
            first.code,
            "e-Tax のデータを作れません",
            [(f"/{p.field or ''}", f"{p.field or ''}：{p.message}") for p in made.problems],
        )
    with receive(io.BytesIO(made.document), file_name(year, kind)) as plain:
        received = replace(plain, media_type=MEDIA_TYPE)
        resources.store.put(received.object_key, received.body)
        with resources.database.write() as connection:
            ctx = Context(connection, actor)
            # 保存の間に、確定を解除したか決算を取り込み直したら、保存しない
            if origin is None or reports.etax_origin(ctx, year, kind) != origin:
                return
            if reports.etax_status(ctx, year, kind).is_current:
                return
            document_id = documents.insert_file(
                connection, received, actor, kind="GENERATED", received_as="ELECTRONIC"
            )
            store.insert_etax(
                connection,
                new_id(),
                year,
                kind,
                document_id=document_id,
                import_id=origin.closing_import_id,
                run_id=origin.calculation_run_id,
                procedure_version=made.procedure.version,
                created_at=now_utc(),
            )
