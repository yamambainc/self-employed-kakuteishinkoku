"""明細のファイルの検証、重複の照合、取込。"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any, Literal

from service_platform import paging
from service_platform.api import Output
from service_platform.clock import now_utc
from service_platform.files import Received
from service_platform.ids import new_id
from service_platform.problems import conflict, unprocessable
from sqlalchemy import Row, func, select

from books.adapters import ADAPTERS, Adapter
from books.adapters.errors import InvalidFile
from books.domain.coverage import (
    DAY,
    Coverage,
    balance_after,
    conflicting_days,
    missing_periods,
)
from books.domain.names import normalize_or_none
from books.domain.statement import LineKey, Statement, StatementLine, line_keys
from books.store import schema
from books.usecase import documents, sources, suggestions, transactions
from books.usecase.context import Context


class ImportResult(Output):
    """dry_run では import_id が空になる。"""

    import_id: str | None
    format: str
    format_name: str
    source_id: str
    source_name: str
    period: sources.Period
    checks: list[Literal["BALANCE", "COUNT", "TOTAL"]]
    new_count: int
    duplicate_count: int
    auto_posted_count: int
    # 新しい明細のうち、取引を作り始める日より前で、取引を作らないもの
    before_booking_count: int
    missing_periods: list[sources.Period]


class ImportRecord(Output):
    id: str
    imported_at: str
    source_id: str
    source_name: str
    format: str
    file_name: str
    document_id: str
    period: sources.Period
    new_count: int
    duplicate_count: int


class ImportPage(paging.Page):
    items: list[ImportRecord]


def read(content: bytes, format_name: str | None) -> tuple[Adapter, Statement]:
    """形式を決めて読む。データベースは見ない。"""
    adapter = _choose(content, format_name)
    try:
        return adapter, adapter.parse(content)
    except InvalidFile as error:
        raise unprocessable(
            "invalid_file",
            "ファイルの内容が正しくないため、取り込めません",
            [(f"/rows/{no}" if no else "/file", reason) for no, reason in error.errors[:50]],
        ) from None


def _choose(content: bytes, name: str | None) -> Adapter:
    if name is not None:
        for adapter in ADAPTERS:
            if name == adapter.NAME:
                return adapter
        raise unprocessable("unsupported_format", "対応していない形式です")
    matches = [(a, a.detect(content)) for a in ADAPTERS]
    certain = [a for a, m in matches if m == "YES"]
    if len(certain) == 1:
        return certain[0]
    possible = [a for a, m in matches if m != "NO"]
    if possible:
        raise unprocessable(
            "ambiguous_format",
            "形式を 1 つに決められません。形式を選んでください",
            formats=[{"code": a.NAME, "name": a.LABEL} for a in possible],
        )
    raise unprocessable("unsupported_format", "対応していない形式のファイルです")


def run(
    ctx: Context,
    received: Received,
    adapter: Adapter,
    statement: Statement,
    source_id: str | None,
    *,
    dry_run: bool,
) -> ImportResult:
    source = _find_source(ctx, statement, adapter, source_id)
    d = schema.document
    if ctx.connection.execute(
        select(d.c.id).where(d.c.sha256 == received.sha256, d.c.kind == "IMPORT_FILE")
    ).first():
        raise conflict("file_already_imported", "同じ内容のファイルを取り込み済みです")

    keys = line_keys(statement.lines)
    known = _known_lines(ctx, source.id)
    covered = sources.coverages(ctx, source.id)
    new = Coverage(
        statement.period_from, statement.period_to, statement.exported_on, statement.opening_amount
    )
    _check_conflicts(covered, known, new, keys)
    _check_continuity(covered, known, new, statement)

    document_id = documents.insert_file(ctx, received, kind="IMPORT_FILE", received_as="ELECTRONIC")
    file_id = new_id()
    new_count = sum(1 for k in keys if (k.identity_key, k.occurrence_no) not in known)
    ctx.connection.execute(
        schema.import_file.insert().values(
            id=file_id,
            source_id=source.id,
            document_id=document_id,
            format=statement.format,
            period_from=statement.period_from.isoformat(),
            period_to=statement.period_to.isoformat(),
            exported_on=statement.exported_on.isoformat(),
            opening_amount=statement.opening_amount,
            closing_amount=statement.closing_amount,
            new_count=new_count,
            duplicate_count=len(keys) - new_count,
            imported_at=now_utc(),
            actor=ctx.actor,
        )
    )
    created, before_booking = _store_lines(ctx, source, file_id, statement.lines, keys, known)
    posted = sum(suggestions.auto_post(ctx, t) for t in created)
    return ImportResult(
        import_id=None if dry_run else file_id,
        format=statement.format,
        format_name=adapter.LABEL,
        source_id=source.id,
        source_name=source.name,
        period=sources.Period(start=statement.period_from, end=statement.period_to),
        checks=list(statement.checks),
        new_count=new_count,
        duplicate_count=len(keys) - new_count,
        auto_posted_count=posted,
        before_booking_count=before_booking,
        missing_periods=sources.periods(missing_periods([*covered, new])),
    )


def change_source(
    ctx: Context, source_id: str, patch: sources.ImportSourcePatch
) -> sources.ImportSource:
    """取込元を変える。取引を作り始める日を早めたら、抜けていた取引を作る。"""
    sources.update_source(ctx, source_id, patch)
    for line_id in sources.unbooked_lines(ctx, source_id):
        suggestions.auto_post(ctx, transactions.create_for_line(ctx, line_id))
    return sources.get_source(ctx, source_id)


def _find_source(
    ctx: Context, statement: Statement, adapter: Adapter, source_id: str | None
) -> Row[Any]:
    s = schema.import_source
    account_hash = (
        hashlib.sha256(statement.account_identity.encode()).hexdigest()
        if statement.account_identity
        else None
    )
    found = None
    if account_hash:
        found = ctx.connection.execute(
            select(s).where(s.c.external_account_hash == account_hash)
        ).one_or_none()
    if source_id is not None:
        chosen = ctx.connection.execute(select(s).where(s.c.id == source_id)).one_or_none()
        if chosen is None:
            raise unprocessable(
                "source_required",
                "取込元を選んでください",
                [("/source_id", "登録していない取込元です")],
            )
        if account_hash and chosen.external_account_hash != account_hash:
            raise unprocessable(
                "source_account_mismatch", "選んだ取込元と、ファイルの口座番号が違います"
            )
        return chosen
    if found is None:
        raise unprocessable(
            "source_required",
            "この口座の取込元が登録されていません",
            detected={
                "format": statement.format,
                "format_name": adapter.LABEL,
                "external_account_hash": account_hash,
                "account_label": statement.account_label,
                "period": {
                    "from": statement.period_from.isoformat(),
                    "to": statement.period_to.isoformat(),
                },
            },
        )
    return found


def _known_lines(ctx: Context, source_id: str) -> dict[tuple[str, int], Row[Any]]:
    x = schema.source_line
    rows = ctx.connection.execute(select(x).where(x.c.source_id == source_id))
    return {(r.identity_key, r.occurrence_no): r for r in rows}


def _check_conflicts(
    covered: Sequence[Coverage],
    known: dict[tuple[str, int], Row[Any]],
    new: Coverage,
    keys: Sequence[LineKey],
) -> None:
    old_days: dict[date, set[LineKey]] = defaultdict(set)
    for r in known.values():
        day = date.fromisoformat(r.line_date)
        old_days[day].add(LineKey(day, r.identity_key, r.occurrence_no))
    new_days: dict[date, set[LineKey]] = defaultdict(set)
    for key in keys:
        new_days[key.line_date].add(key)
    days = conflicting_days(covered, old_days, new, new_days)
    if days:
        raise conflict(
            "statement_conflict",
            "取り込み済みの明細と食い違う日があります",
            dates=[d.isoformat() for d in days],
        )


def _check_continuity(
    covered: Sequence[Coverage],
    known: dict[tuple[str, int], Row[Any]],
    new: Coverage,
    statement: Statement,
) -> None:
    """取込済みの期間とつながる所で、残高が合うこと。"""
    if statement.opening_amount is None:
        return
    old_totals: dict[date, int] = defaultdict(int)
    for r in known.values():
        old_totals[date.fromisoformat(r.line_date)] += (
            r.amount if r.direction == "IN" else -r.amount
        )
    before = new.period_from - DAY
    expected = balance_after(before, covered, old_totals)
    wrong = [before] if expected is not None and expected != statement.opening_amount else []

    # 後ろの期間を先に取り込んでいるとき
    new_totals: dict[date, int] = defaultdict(int)
    for line in statement.lines:
        new_totals[line.line_date] += line.signed_amount
    for c in covered:
        end = c.period_from - DAY
        if c.opening_amount is None or not new.is_complete(end):
            continue
        if balance_after(end, [new], new_totals) != c.opening_amount:
            wrong.append(end)
    if wrong:
        raise conflict(
            "balance_discontinuity",
            "直前の期間の残高とつながりません",
            dates=[d.isoformat() for d in sorted(set(wrong))],
        )


def _store_lines(
    ctx: Context,
    source: Row[Any],
    file_id: str,
    lines: Sequence[StatementLine],
    keys: Sequence[LineKey],
    known: dict[tuple[str, int], Row[Any]],
) -> tuple[list[str], int]:
    c, x = ctx.connection, schema.source_line
    created: list[str] = []
    before_booking = 0
    for line, key in zip(lines, keys, strict=True):
        existing = known.get((key.identity_key, key.occurrence_no))
        names = {
            "counterparty_raw": line.counterparty,
            "counterparty_norm": normalize_or_none(line.counterparty),
            "description": line.description,
        }
        if existing is not None:
            line_id = existing.id
            filled = {n: v for n, v in names.items() if v and not existing._mapping[n]}
            if filled:
                c.execute(x.update().where(x.c.id == line_id).values(**filled))
        else:
            line_id = new_id()
            c.execute(
                x.insert().values(
                    id=line_id,
                    source_id=source.id,
                    line_date=line.line_date.isoformat(),
                    direction=line.direction,
                    amount=line.amount,
                    balance_amount=line.balance_amount,
                    identity_key=key.identity_key,
                    occurrence_no=key.occurrence_no,
                    kind_code=line.kind_code,
                    state="CONFIRMED",
                    **names,
                )
            )
            if source.nature == "LEDGER":
                if line.line_date.isoformat() >= source.booking_started_on:
                    created.append(transactions.create_for_line(ctx, line_id))
                else:
                    before_booking += 1
        c.execute(
            schema.source_line_origin.insert().values(
                import_file_id=file_id,
                row_no=line.row_no,
                source_line_id=line_id,
                raw_json=json.dumps(list(line.raw), ensure_ascii=False),
            )
        )
    return created, before_booking


def history(ctx: Context, cursor: str | None, limit: int) -> ImportPage:
    """取込の履歴を、新しい順に返す。"""
    c = ctx.connection
    f, s, d = schema.import_file, schema.import_source, schema.document
    total = c.execute(select(func.count()).select_from(f)).scalar_one()
    query = (
        select(f, s.c.name.label("source_name"), d.c.file_name)
        .join(s, s.c.id == f.c.source_id)
        .join(d, d.c.id == f.c.document_id)
        .order_by(f.c.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        # 新しい順なので、cursor より小さい ID を続きとする
        query = query.where(f.c.id < paging.decode(cursor, 1)[0])
    rows = c.execute(query).all()
    page = rows[:limit]
    return ImportPage(
        items=[_record(r) for r in page],
        total=total,
        next_cursor=paging.encode([page[-1].id]) if len(rows) > limit else None,
    )


def _record(row: Row[Any]) -> ImportRecord:
    return ImportRecord(
        id=row.id,
        imported_at=row.imported_at,
        source_id=row.source_id,
        source_name=row.source_name,
        format=row.format,
        file_name=row.file_name,
        document_id=row.document_id,
        period=sources.Period(start=row.period_from, end=row.period_to),
        new_count=row.new_count,
        duplicate_count=row.duplicate_count,
    )
