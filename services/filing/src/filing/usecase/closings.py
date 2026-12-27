"""決算スナップショットの取込と、決算サービスとの照合。"""

import json
from dataclasses import dataclass
from typing import Literal, Self

import closing_contract as contract
from pydantic import model_validator
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, unprocessable
from sqlalchemy import Row, select

from filing.books_client import BooksClient, BooksUnavailable, Snapshot
from filing.store import schema
from filing.usecase import confirmations
from filing.usecase.context import Context
from filing.usecase.years import get_year, open_year

Kind = Literal["FINAL", "TRIAL"]
Status = Literal[
    "NOT_IMPORTED",
    "UP_TO_DATE",
    "UP_TO_DATE_SAME_CONTENT",
    "NEWER_AVAILABLE",
    "WITHDRAWN",
    "NOT_FOUND",
    "TRIAL_CURRENT",
    "TRIAL_OUTDATED",
    "FINAL_AVAILABLE",
    "UNKNOWN",
]
# 「最新」と同じに扱う結果
LATEST = ("UP_TO_DATE", "UP_TO_DATE_SAME_CONTENT")


class ClosingFigures(Output):
    """取り込む前に比べる金額。"""

    revenue_amount: int
    expense_amount: int
    income_before_deductions_amount: int
    withheld_amount: int


class ImportedClosing(Output):
    id: str
    year: int
    kind: Kind
    snapshot_id: str | None
    revision: int | None
    # 決算を締めた日時。試算では空
    snapshot_created_at: str | None
    imported_at: str
    content_sha256: str
    return_type: contract.ReturnType
    consumption_tax_method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]
    tax_accounting: Literal["INCLUDED", "EXCLUDED"]
    figures: ClosingFigures
    # 試算で、登録したものとみなした仕訳と、残っている作業
    trial_notes: list[str]


class Available(Output):
    kind: Kind
    snapshot_id: str | None
    revision: int | None
    created_at: str | None


class ClosingStatus(Output):
    imported: ImportedClosing | None
    status: Status
    # 決算サービスの現在の版。締めていないか、接続できなければ空
    available: Available | None


class ImportInput(Input):
    kind: Kind
    snapshot_id: str | None = None

    @model_validator(mode="after")
    def _version(self) -> Self:
        if (self.kind == "FINAL") != (self.snapshot_id is not None):
            raise ValueError("確定した決算では、取り込む版を指定してください")
        return self


class ImportResult(Output):
    """取り込んだ（dry_run では、取り込む）決算と、今の決算。"""

    closing: ImportedClosing
    before: ImportedClosing | None
    # やり直しが要る確認
    invalidated: list[str]


# 参照


def active_row(ctx: Context, year: int) -> Row[tuple[object, ...]] | None:
    i, y = schema.closing_import, schema.filing_year
    return ctx.connection.execute(
        select(i).join(y, y.c.active_import_id == i.c.id).where(y.c.year == year)
    ).one_or_none()


def active(ctx: Context, year: int) -> tuple[ImportedClosing, contract.ClosingContent] | None:
    """計算に使う決算と、その内容。"""
    row = active_row(ctx, year)
    return None if row is None else read(row)


def by_id(ctx: Context, import_id: str) -> tuple[ImportedClosing, contract.ClosingContent]:
    i = schema.closing_import
    return read(ctx.connection.execute(select(i).where(i.c.id == import_id)).one())


def read(row: Row[tuple[object, ...]]) -> tuple[ImportedClosing, contract.ClosingContent]:
    v = row._mapping
    try:
        content = contract.decode(v["content"])
    except contract.UnsupportedVersionError as error:
        raise _unsupported(error) from error
    settings = content.settings
    return (
        ImportedClosing(
            id=v["id"],
            year=v["year"],
            kind=v["kind"],
            snapshot_id=v["snapshot_id"],
            revision=v["revision"],
            snapshot_created_at=v["snapshot_created_at"],
            imported_at=v["imported_at"],
            content_sha256=v["content_sha256"],
            return_type=settings.return_type,
            consumption_tax_method=settings.consumption_tax_method,
            tax_accounting=settings.tax_accounting,
            figures=figures(content),
            trial_notes=json.loads(v["trial_notes_json"]) if v["trial_notes_json"] else [],
        ),
        content,
    )


def line_amount(content: contract.ClosingContent, *lines: str) -> int:
    return sum(r.amount for r in content.income_statement.rows if r.report_line in lines)


def figures(content: contract.ClosingContent) -> ClosingFigures:
    income = content.income_statement.income_before_deductions_amount
    revenue = sum(
        r.amount
        for r in content.income_statement.rows
        if contract.REPORT_LINES[r.report_line].category == "REVENUE"
    )
    return ClosingFigures(
        revenue_amount=revenue,
        expense_amount=revenue - income,
        income_before_deductions_amount=income,
        withheld_amount=sum(w.withheld_amount for w in content.withholdings),
    )


# 照合


def imported(ctx: Context, year: int) -> ImportedClosing | None:
    get_year(ctx, year)
    found = active(ctx, year)
    return found[0] if found else None


def compare(books: BooksClient, year: int, imported: ImportedClosing | None) -> ClosingStatus:
    """取り込んだ決算と、決算サービスの今の状態を比べる。"""
    try:
        current = books.current(year)
        found = _status(books, year, imported, current)
    except BooksUnavailable:
        return ClosingStatus(imported=imported, status="UNKNOWN", available=None)
    return ClosingStatus(
        imported=imported,
        status=found,
        available=Available(
            kind="FINAL",
            snapshot_id=current.id,
            revision=current.revision,
            created_at=current.created_at,
        )
        if current
        else None,
    )


def _status(
    books: BooksClient,
    year: int,
    imported: ImportedClosing | None,
    current: Snapshot | None,
) -> Status:
    if imported is None:
        return "NOT_IMPORTED"
    if imported.kind == "TRIAL":
        if current:
            return "FINAL_AVAILABLE"
        try:
            is_same = books.trial_info(year).content_sha256 == imported.content_sha256
        except BooksUnavailable:
            raise
        except Problem:
            # 帳簿が変わって、試算を作れなくなった
            return "TRIAL_OUTDATED"
        return "TRIAL_CURRENT" if is_same else "TRIAL_OUTDATED"
    assert imported.snapshot_id is not None
    source = books.find(imported.snapshot_id)
    if source is None or source.content_sha256 != imported.content_sha256:
        return "NOT_FOUND"
    if current is None:
        return "WITHDRAWN"
    if current.id == imported.snapshot_id:
        return "UP_TO_DATE"
    if current.content_sha256 == imported.content_sha256:
        return "UP_TO_DATE_SAME_CONTENT"
    return "NEWER_AVAILABLE"


# 取込


@dataclass(frozen=True)
class Fetched:
    """決算サービスから受け取り、検査した内容。"""

    kind: Kind
    snapshot_id: str | None
    revision: int | None
    created_at: str | None
    content: bytes
    content_sha256: str
    contract_version: str
    trial_notes: list[str] | None


def check_open(ctx: Context, year: int) -> None:
    open_year(ctx, year)


def fetch(books: BooksClient, year: int, data: ImportInput) -> Fetched:
    """受け取って検査する。トランザクションの外で行う。"""
    notes = None
    if data.kind == "TRIAL":
        trial = books.trial(year)
        info, raw, notes = trial.snapshot, trial.content, trial.notes
    else:
        current = books.current(year)
        if current is None or current.id != data.snapshot_id:
            raise conflict(
                "snapshot_not_current", "決算が締め直されています。もう一度確かめてください"
            )
        info, raw = current, books.content(str(current.id))
    if contract.digest(raw) != info.content_sha256:
        raise conflict(
            "snapshot_hash_mismatch",
            "受け取った決算が、版の情報と合いません。帳簿が変わっていないか確かめて、"
            "もう一度取り込んでください",
        )
    try:
        content = contract.decode(raw)
    except (contract.UnsupportedVersionError, ValueError) as error:
        raise _unsupported(error) from error
    if content.year != year or content.kind != data.kind:
        raise conflict("snapshot_hash_mismatch", "違う年分か種類の決算を受け取りました")
    return Fetched(
        kind=data.kind,
        snapshot_id=info.id,
        revision=info.revision,
        created_at=info.created_at,
        content=raw,
        content_sha256=info.content_sha256,
        contract_version=content.contract_version,
        trial_notes=notes,
    )


def _unsupported(error: Exception) -> Problem:
    del error  # 内容の値を含むことがあるので、応答に入れない
    return unprocessable(
        "contract_unsupported",
        "この版の決算は読めません。ツールを更新するか、決算を締め直してください",
    )


def save(ctx: Context, year: int, fetched: Fetched) -> ImportResult:
    open_year(ctx, year)
    before = active(ctx, year)
    import_id = new_id()
    c, i, y = ctx.connection, schema.closing_import, schema.filing_year
    c.execute(
        i.insert().values(
            id=import_id,
            year=year,
            kind=fetched.kind,
            snapshot_id=fetched.snapshot_id,
            revision=fetched.revision,
            snapshot_created_at=fetched.created_at,
            contract_version=fetched.contract_version,
            content=fetched.content,
            content_sha256=fetched.content_sha256,
            trial_notes_json=json.dumps(fetched.trial_notes, ensure_ascii=False)
            if fetched.trial_notes is not None
            else None,
            imported_at=now_utc(),
            actor=ctx.actor,
        )
    )
    c.execute(y.update().where(y.c.year == year).values(active_import_id=import_id))
    closing, content = by_id(ctx, import_id)
    invalidated: set[confirmations.Code] = set()
    if before and before[0].return_type != closing.return_type:
        invalidated |= {"ELECTRONIC_BOOKS_KEPT", "ELECTRONIC_BOOKS_NOTICE"}
    if before and before[1].withholdings != content.withholdings:
        invalidated.add("UNPAID_WITHHOLDING")
    return ImportResult(
        closing=closing,
        before=before[0] if before else None,
        invalidated=confirmations.invalidate(ctx, year, invalidated),
    )
