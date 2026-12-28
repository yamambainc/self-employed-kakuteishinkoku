"""申告の書類。欄の値、転記の一覧、控えの PDF。"""

import io
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final, Literal

import closing_contract as contract
from service_platform import documents as stored
from service_platform.api import Output
from service_platform.clock import now_utc, today_jst
from service_platform.files import receive
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, unprocessable
from service_platform.sheets import Column, Section, Sheet, to_pdf
from sqlalchemy import Connection, Row, func, select

from filing.etax import procedures
from filing.etax.procedures import Kind
from filing.forms.definition import Form, Report, find
from filing.forms.render import Rendered, RenderedPage, render
from filing.services import Services
from filing.store import schema
from filing.usecase import calculation, closings, consumption_tax, form_values
from filing.usecase.context import Context
from filing.usecase.years import get_year

NAMES: Final[dict[Report, str]] = {
    "blue-return": "青色申告決算書",
    "income-expense-statement": "収支内訳書",
    "income-tax-return": "確定申告書",
    "consumption-tax-return": "消費税の申告書と付表",
}
FOOTER = "申告の控え（提出には使えません）"
# 保存したものを示すとき、利用者が確かめる必要の無い照合の結果
_PASSABLE = (*closings.LATEST, "UNKNOWN")

State = Literal["PREVIEW", "FINAL"]


class SavedReport(Output):
    report: Report
    name: str
    # 確定したときに保存した控え。確定の前と、保存に失敗したときは空
    document_id: str | None


class EtaxStatus(Output):
    """保存したデータ。"""

    document_id: str | None
    procedure_version: str | None
    # 今日受け付けている版と、今の申告情報で作ったものか
    is_current: bool


class NotMade(Output):
    name: str
    reason: str


class ConsumptionTaxReport(Output):
    """消費税の申告書と付表。所得税の書類とは別に、出力できるかを決める。"""

    name: str
    # 申告を確定したときに保存した控え
    document_id: str | None
    etax: EtaxStatus
    # 作れない理由
    blocked: list[calculation.FilingNotice]
    not_made: list[NotMade]


class ReportList(Output):
    state: State
    finalized_at: str | None
    reports: list[SavedReport]
    # 所得税の e-Tax のデータ。確定の前は空
    etax: EtaxStatus | None
    # 書類を出力できない理由
    blocked: list[calculation.FilingNotice]
    # この年分で要るが、このツールでは作らない書類。計算できないうちは空
    not_made: list[NotMade]
    # 免税の年分では空
    consumption_tax: ConsumptionTaxReport | None


class Transcription(Output):
    report: Report
    title: str
    year: int
    state: State
    pages: list[RenderedPage]


@dataclass(frozen=True)
class Prepared:
    """書類 1 つの、欄ごとの値。"""

    year: int
    title: str
    # 帳票ごとの定義。消費税の申告書だけは、付表も含む
    forms: tuple[Form, ...]
    rendered: Rendered
    state: State
    is_trial: bool


def names(return_type: str) -> tuple[Report, ...]:
    """年分で使う、所得税の書類。"""
    first: Report = "blue-return" if return_type == "BLUE" else "income-expense-statement"
    return (first, "income-tax-return")


def not_made(found: calculation.Calculated) -> Iterator[NotMade]:
    """この年分で要るが、このツールでは作らない書類。"""
    kinds = {x.kind for x in found.inputs.other_incomes}
    deductions = {x.kind: x for x in found.inputs.deductions}
    carried = {x.value.kind.value for x in found.losses} | {
        x.kind.value for x in found.result.new_losses
    }
    statement = NAMES[names(found.closing.return_type)[0]]
    stocks = kinds & {"GENERAL_STOCK", "LISTED_STOCK"}
    if "REAL_ESTATE" in kinds:
        yield NotMade(name=f"{statement}（不動産所得用）", reason="不動産所得がある")
    if "TRANSFER" in kinds:
        yield NotMade(name="譲渡所得の内訳書（総合課税用）", reason="総合課税の譲渡所得がある")
    if stocks:
        yield NotMade(
            name="株式等に係る譲渡所得等の金額の計算明細書", reason="株式等の譲渡所得がある"
        )
    if "LISTED_STOCK" in carried or {"LISTED_STOCK", "LISTED_DIVIDEND"} <= kinds:
        yield NotMade(
            name="確定申告書付表（上場株式等に係る譲渡損失の損益通算及び繰越控除用）",
            reason="上場株式等の譲渡損失を、配当と通算するか、繰り越すとき",
        )
    if "FUTURES" in kinds:
        yield NotMade(
            name="先物取引に係る雑所得等の金額の計算明細書", reason="先物取引の所得がある"
        )
    if "FUTURES" in carried:
        yield NotMade(
            name="確定申告書付表（先物取引に係る繰越損失用）", reason="先物取引の損失を繰り越す"
        )
    if medical := deductions.get("MEDICAL"):
        yield NotMade(
            name="セルフメディケーション税制の明細書"
            if medical.is_self_medication
            else "医療費控除の明細書",
            reason="医療費控除を受ける",
        )
    allowance = found.content.breakdowns.bad_debt_allowance
    if allowance and allowance.individual_amount:
        yield NotMade(
            name="個別評価による貸倒引当金に関する明細書",
            reason="個別評価の貸倒引当金を繰り入れている",
        )


def is_finalized(ctx: Context, year: int) -> bool:
    return get_year(ctx, year).state == "FINALIZED"


def list_reports(ctx: Context, year: int) -> ReportList:
    is_final = is_finalized(ctx, year)
    found = closings.active(ctx, year)
    if found is None:
        raise conflict("closing_not_imported", "決算を取り込んでいません")
    event = latest_event(ctx.connection, year) if is_final else None
    saved = _saved(ctx.connection, event.calculation_run_id) if event else {}
    missing: list[NotMade] = []
    try:
        calculated = calculation.run(ctx, year)
        missing = list(not_made(calculated))
        blocked = calculation.blocked(ctx, calculated)
    except Problem as error:
        blocked = [
            calculation.FilingNotice(code=error.code, message=detail)
            for detail in ([d for _, d in error.errors] or [error.title])
        ]
    settings = found[0]
    return ReportList(
        state="FINAL" if is_final else "PREVIEW",
        finalized_at=event.occurred_at if event else None,
        reports=[
            SavedReport(report=name, name=NAMES[name], document_id=saved.get(name))
            for name in names(settings.return_type)
        ],
        etax=etax_status(ctx, year, "income-tax") if is_final else None,
        blocked=blocked,
        not_made=missing,
        consumption_tax=_consumption_tax(ctx, year, found[1], saved),
    )


def _consumption_tax(
    ctx: Context, year: int, content: contract.ClosingContent, saved: dict[str, str]
) -> ConsumptionTaxReport | None:
    if content.consumption_tax.status == "EXEMPT":
        return None
    problem = consumption_tax.problem(ctx, year)
    return ConsumptionTaxReport(
        name=NAMES[consumption_tax.REPORT],
        document_id=saved.get(consumption_tax.REPORT),
        etax=etax_status(ctx, year, "consumption-tax"),
        blocked=[calculation.FilingNotice(code=problem.code, message=problem.title)]
        if problem
        else [],
        not_made=[
            NotMade(name=name, reason=reason) for name, reason in consumption_tax.not_made(content)
        ],
    )


def latest_event(connection: Connection, year: int) -> Row[tuple[object, ...]] | None:
    """その年分の、最後の確定か解除の記録。"""
    e = schema.filing_year_event
    return connection.execute(
        select(e).where(e.c.year == year).order_by(e.c.occurred_at.desc(), e.c.id.desc()).limit(1)
    ).one_or_none()


def _saved(connection: Connection, run_id: str) -> dict[str, str]:
    g = schema.generated_report
    return {
        r.report: r.document_id
        for r in connection.execute(
            select(g).where(g.c.calculation_run_id == run_id, g.c.format == "PDF")
        )
    }


@dataclass(frozen=True)
class EtaxOrigin:
    """データのもとにする決算と計算。"""

    closing_import_id: str
    # 消費税を、申告の確定の前に作るときは空
    calculation_run_id: str | None


def etax_origin(ctx: Context, year: int, kind: Kind) -> EtaxOrigin | None:
    event = latest_event(ctx.connection, year)
    if event is not None and event.kind == "FINALIZE":
        return EtaxOrigin(event.closing_import_id, event.calculation_run_id)
    active = closings.active_row(ctx, year)
    if kind == "income-tax" or active is None:
        return None
    return EtaxOrigin(active.id, None)


def saved_etax(ctx: Context, year: int, kind: Kind) -> Row[Any] | None:
    """今の決算か計算から保存した、最後の e-Tax のデータ。"""
    origin = etax_origin(ctx, year, kind)
    if origin is None:
        return None
    g, d = schema.generated_report, schema.document
    # 消費税は決算と見出しだけで決まるので、確定の前に作ったものも、そのまま使える
    source = (
        g.c.calculation_run_id == origin.calculation_run_id
        if kind == "income-tax"
        else g.c.closing_import_id == origin.closing_import_id
    )
    return ctx.connection.execute(
        select(d, g.c.procedure_version, g.c.created_at.label("made_at"))
        .join(g, g.c.document_id == d.c.id)
        .where(source, g.c.report == kind, g.c.format == "XTX")
        .order_by(g.c.created_at.desc(), g.c.id.desc())
        .limit(1)
    ).one_or_none()


def etax_status(ctx: Context, year: int, kind: Kind) -> EtaxStatus:
    saved = saved_etax(ctx, year, kind)
    found = closings.active(ctx, year)
    form = (
        consumption_tax.closing_form(found[1].consumption_tax)
        if found and kind == "consumption-tax"
        else None
    )
    procedure = procedures.find(kind, year, today_jst(), form)
    return EtaxStatus(
        document_id=saved.id if saved else None,
        procedure_version=saved.procedure_version if saved else None,
        is_current=bool(
            saved
            and procedure
            and saved.procedure_version == procedure.version
            and not _heading_changed(ctx, saved.made_at)
        ),
    )


def _heading_changed(ctx: Context, since: str) -> bool:
    """氏名などの見出しに使う申告情報を、その後に変えたか。"""
    a = schema.audit_log
    kind = func.json_extract(func.coalesce(a.c.after_json, a.c.before_json), "$.type")
    return (
        ctx.connection.execute(
            select(a.c.id)
            .where(
                a.c.table_name == "filing_input",
                a.c.occurred_at > since,
                kind.in_(("TAXPAYER", "BUSINESS")),
            )
            .limit(1)
        ).first()
        is not None
    )


# 欄の値


def checked(ctx: Context, year: int) -> tuple[calculation.Calculated, State]:
    """書類のもとにする計算。出力できない状態なら、理由をエラーにする。"""
    calculated = calculation.run(ctx, year)
    state: State = "FINAL" if is_finalized(ctx, year) else "PREVIEW"
    if state == "FINAL":
        check_unchanged(ctx, calculated)
    for notice in calculation.blocked(ctx, calculated):
        if notice.code.startswith("unsupported"):
            raise conflict(notice.code, notice.message)
        raise unprocessable("verification_failed", notice.message)
    return calculated, state


def prepare(
    ctx: Context, year: int, report: Report, status: closings.Status | None = None
) -> Prepared:
    """書類の欄の値を求める。status は、決算サービスとの照合の結果。"""
    if report == consumption_tax.REPORT:
        return _prepare_consumption_tax(ctx, year, status)
    calculated, state = checked(ctx, year)
    return build(calculated, report, state)


def build(calculated: calculation.Calculated, report: Report, state: State) -> Prepared:
    if report not in names(calculated.closing.return_type):
        raise conflict("report_not_applicable", "この年分では使わない書類です")
    forms = find(report, calculated.year)
    if not forms:
        raise conflict(
            "form_not_available",
            f"{calculated.year} 年分の{NAMES[report]}の様式に、まだ対応していません",
        )
    return Prepared(
        year=calculated.year,
        title=forms[0].title,
        forms=forms,
        rendered=render(forms[0], form_values.build(calculated)),
        state=state,
        is_trial=calculated.closing.kind == "TRIAL",
    )


def _prepare_consumption_tax(ctx: Context, year: int, status: closings.Status | None) -> Prepared:
    """確定した決算と見出しだけで決まるので、申告の確定を待たずに確定版にする。"""
    found = consumption_tax.load(ctx, year)
    is_final = is_finalized(ctx, year) or (not found.is_trial and status in closings.LATEST)
    if is_final:
        consumption_tax.check_complete(found)
    return Prepared(
        year=year,
        title=found.title,
        forms=found.forms,
        rendered=found.rendered,
        state="FINAL" if is_final else "PREVIEW",
        is_trial=found.is_trial,
    )


def check_unchanged(ctx: Context, calculated: calculation.Calculated) -> None:
    """確定したときに固定した計算と、同じ結果になること。ツールの更新で変わることがある。"""
    event = latest_event(ctx.connection, calculated.year)
    r = schema.calculation_run
    saved = ctx.connection.execute(
        select(r.c.input_hash).where(r.c.id == (event.calculation_run_id if event else None))
    ).scalar()
    if saved != calculated.input_hash:
        raise conflict(
            "calculation_changed",
            "確定したときと、計算の結果が変わりました。保存した控えはそのまま使えます。"
            "新しい計算で作り直すときは、確定を解除してください",
        )


def transcription(
    ctx: Context, year: int, report: Report, status: closings.Status
) -> Transcription:
    found = prepare(ctx, year, report, status)
    return Transcription(
        report=report,
        title=found.title,
        year=year,
        state=found.state,
        pages=found.rendered.pages,
    )


# 控えの PDF


def preview(ctx: Context, year: int, report: Report, status: closings.Status) -> tuple[bytes, str]:
    """申告を確定する前の控えと、ファイルの名前。保存しない。"""
    found = prepare(ctx, year, report, status)
    return pdf(found), file_name(year, report, is_final=found.state == "FINAL")


def pdf(found: Prepared) -> bytes:
    """控え。値の無い欄は省く。"""
    marks = [] if found.state == "FINAL" else ["確認用", *(["試算"] if found.is_trial else [])]
    return to_pdf(
        Sheet(
            title=f"{found.year} 年分 {found.title}",
            columns=[
                Column("項目コード", 12),
                Column("欄", 58),
                Column("内容", 30),
                Column("金額（円）", 20, is_amount=True),
            ],
            sections=[
                Section(
                    page.title,
                    [
                        (
                            line.code,
                            line.label,
                            None if line.is_amount else line.text,
                            line.text if line.is_amount else None,
                        )
                        for line in page.lines
                        if line.text
                    ],
                )
                for page in found.rendered.pages
            ],
            mark="　".join(marks),
            footer=FOOTER,
            is_portrait=True,
        )
    )


def file_name(year: int, report: Report, *, is_final: bool) -> str:
    return f"{year}年分_{NAMES[report]}_{'控え' if is_final else '確認用'}.pdf"


def saved_document(ctx: Context, year: int, report: Report) -> Row[tuple[object, ...]] | None:
    """確定したときに保存した控え。"""
    event = latest_event(ctx.connection, year)
    if event is None or event.kind != "FINALIZE":
        return None
    g, d = schema.generated_report, schema.document
    return ctx.connection.execute(
        select(d)
        .join(g, g.c.document_id == d.c.id)
        .where(
            g.c.calculation_run_id == event.calculation_run_id,
            g.c.report == report,
            g.c.format == "PDF",
        )
    ).one_or_none()


def save(services: Services, actor: str, year: int) -> None:
    """確定した年分の、まだ保存していない控えを保存する。"""
    with services.database.read() as connection:
        ctx = Context(connection, actor)
        event = latest_event(connection, year)
        if event is None or event.kind != "FINALIZE":
            raise conflict("filing_not_finalized", f"{year} 年分の申告は確定していません")
        saved = _saved(connection, event.calculation_run_id)
        closing = closings.active(ctx, year)
        assert closing is not None
        files = [
            (name, pdf(prepare(ctx, year, name)))
            for name in _to_save(ctx, year, closing[1])
            if name not in saved
        ]
    for name, raw in files:
        with receive(io.BytesIO(raw), file_name(year, name, is_final=True)) as received:
            services.store.put(received.object_key, received.body)
            with services.database.write() as connection:
                # 保存の間に確定を解除したら、書類を付けない
                now = latest_event(connection, year)
                if now is None or now.id != event.id:
                    return
                if name in _saved(connection, event.calculation_run_id):
                    continue
                document_id = stored.insert(
                    connection,
                    schema.document,
                    received,
                    actor,
                    kind="GENERATED",
                    received_as="ELECTRONIC",
                )
                connection.execute(
                    schema.generated_report.insert().values(
                        id=new_id(),
                        year=year,
                        document_id=document_id,
                        report=name,
                        format="PDF",
                        closing_import_id=event.closing_import_id,
                        calculation_run_id=event.calculation_run_id,
                        created_at=now_utc(),
                    )
                )


def has_consumption_tax(ctx: Context, year: int) -> bool:
    """消費税の申告書を作れる年分か。"""
    return consumption_tax.problem(ctx, year) is None


def _to_save(ctx: Context, year: int, content: contract.ClosingContent) -> Iterator[Report]:
    yield from names(content.settings.return_type)
    if has_consumption_tax(ctx, year):
        yield consumption_tax.REPORT


def check_status(status: closings.Status, acknowledged: str | None) -> None:
    """確定した書類を渡す前に、もとの決算が今も最新かを確かめてもらう。"""
    if status not in _PASSABLE and acknowledged != status:
        raise conflict(
            "closing_outdated",
            "この書類は、今の決算と違う決算で作ったものです。"
            "申告に使うときは、確定を解除して、決算を取り込み直してください",
            closing_status=status,
        )
