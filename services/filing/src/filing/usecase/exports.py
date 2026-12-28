"""ZIP に入れる、証憑と申告の書類のパスと説明。"""

from collections.abc import Iterator
from pathlib import PurePath
from typing import Final

from export_contract import File, Paths
from service_platform.export import Listing
from service_platform.files import EXTENSIONS

from filing.forms.reports import NAMES
from filing.store import exports as store
from filing.store import finalizations, years
from filing.store import reports as saved
from filing.store.exports import ExportedDocument, LinkedTarget
from filing.types.reports import Report
from filing.usecase import closings, reports
from filing.usecase.context import Context

DIRECTORIES: Final = {"CERTIFICATE": "certificates"}
LABELS: Final = {"CERTIFICATE": "証明書", "GENERATED": "申告の書類", "OTHER": "そのほか"}


def listing(ctx: Context) -> Listing:
    targets = store.linked_targets(ctx.connection)
    current, notes = _current(ctx)
    paths = Paths()
    files = [
        File(
            key=d.id,
            role="DOCUMENT",
            path=_path(d, targets.get(d.id, []), current, paths),
            sha256=d.sha256,
            byte_size=d.byte_size,
            created_at=d.created_at,
            label=LABELS.get(d.kind, LABELS["OTHER"]),
            object_key=d.object_key,
            file_name=d.file_name,
            is_paper_copy=d.is_paper_copy,
            void_reason=d.void_reason,
            lost_at=d.lost_at,
            links=tuple(_target(t) for t in targets.get(d.id, ())),
        )
        for d in store.documents(ctx.connection)
    ]
    return Listing(files, notes)


def _current(ctx: Context) -> tuple[set[str], list[str]]:
    """今の決算と計算から作った書類の、証憑の ID と、入っていないものの説明。"""
    found: set[str] = set()
    notes = []
    for year in (y.year for y in years.registered(ctx.connection)):
        etax = [
            saved_data
            for kind in ("income-tax", "consumption-tax")
            if (saved_data := reports.saved_etax(ctx, year, kind))
        ]
        found |= {e.document_id for e in etax}
        event = finalizations.latest_event(ctx.connection, year)
        if event is None or event.kind != "FINALIZE":
            notes.append(f"{year} 年分は、申告を確定していないので、申告書の控えが入っていません。")
            continue
        pdfs = saved.saved_pdfs(ctx.connection, event.calculation_run_id)
        found |= set(pdfs.values())
        notes += _missing(ctx, year, set(pdfs))
    return found, notes


def _missing(ctx: Context, year: int, pdfs: set[Report]) -> Iterator[str]:
    """確定した年分で、保存できていない書類。保存に失敗しても、確定は有効なので起こる。"""
    closing = closings.active(ctx, year)
    assert closing is not None
    for report in reports.to_save(ctx, year, closing[1]):
        if report not in pdfs:
            yield (
                f"{year} 年分は、{NAMES[report]}の控えを保存できていないので、入っていません。"
                "申告の画面の「5 確定と書類」で保存してから、もう一度出力してください。"
            )
    if reports.saved_etax(ctx, year, "income-tax") is None:
        yield f"{year} 年分は、所得税の .xtx を作っていないので、入っていません。"
    if (
        reports.has_consumption_tax(ctx, year)
        and reports.saved_etax(ctx, year, "consumption-tax") is None
    ):
        yield f"{year} 年分は、消費税の .xtx を作っていないので、入っていません。"


def _path(d: ExportedDocument, targets: list[LinkedTarget], current: set[str], paths: Paths) -> str:
    # 今有効なものだけが、種類ごとのディレクトリに見えるようにする
    head = "voided/" if d.void_reason is not None else ""
    name = PurePath(d.file_name)
    if d.report_year is not None:
        if d.id not in current:
            head += "superseded/"
        return paths.file(f"{head}financial_statements/{d.report_year}", name.stem, name.suffix)
    year = targets[0].year if targets else "年分なし"
    directory = DIRECTORIES.get(d.kind, "other/filing")
    return paths.file(f"{head}{directory}/{year}", name.stem, EXTENSIONS.get(d.media_type, ""))


def _target(target: LinkedTarget) -> str:
    return f"{target.year} 年分の{'繰越損失' if target.is_loss else '申告情報'}"
