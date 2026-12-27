"""明細のファイルの検証、重複の照合、取込。"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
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
    bridged,
    conflicting_days,
    missing_periods,
)
from books.domain.names import normalize_or_none
from books.domain.statement import LineKey, Statement, StatementLine, line_keys
from books.store import schema
from books.usecase import documents, sources, suggestions, transactions
from books.usecase.context import Context

# カードの利用が、確定するまでに変わり得る日数
SETTLEMENT_DAYS = 60
# 確定した日が、確定の前の日より早くなり得る日数
EARLIER_DAYS = 3
_NAMES = ("counterparty_raw", "counterparty_norm", "description")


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
    # 取り込み済みの明細のうち、空だった店名や摘要を補ったもの
    filled_count: int
    auto_posted_count: int
    # 承認番号で、支払いに自動で結び付けた利用明細
    auto_linked_count: int
    # 確定していない利用。確定した後のファイルを取り込むと、置き換わる
    pending_count: int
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
        statement.period_from,
        statement.period_to,
        statement.exported_on,
        statement.opening_amount,
        statement.closing_amount,
        adapter.HAS_PERIOD,
    )
    if source.nature == "LEDGER":
        # 利用明細は、後から行が増えたり、確定で額が変わったりする。残高も動かさない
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
    stored = _store_lines(ctx, source, file_id, statement.lines, keys, known)
    linked = transactions.auto_link(ctx, source.parent_source_id or source.id)
    # 店名が分かった取引にも、ルールを使う。仕訳済みの取引は変えない
    renamed = transactions.unposted_of(ctx, stored.renamed)
    posted = sum(suggestions.auto_post(ctx, t) for t in (*stored.created, *renamed))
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
        filled_count=len(stored.filled),
        auto_posted_count=posted,
        auto_linked_count=linked,
        pending_count=sum(x.state == "PENDING" for x in statement.lines),
        before_booking_count=stored.before_booking,
        missing_periods=sources.periods(
            missing_periods(bridged([*covered, new])) if source.nature == "LEDGER" else []
        ),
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
        if chosen.nature != statement.nature:
            raise unprocessable(
                "source_nature_mismatch",
                "選んだ取込元の種類が、このファイルと合いません",
                [("/source_id", _NATURES[statement.nature])],
            )
        if account_hash and chosen.external_account_hash is None and found is None:
            # 口座番号の無い形式で登録した取込元。残高のつながりは、この後の検査で確かめる
            values = {
                "external_account_hash": account_hash,
                "account_label": statement.account_label,
            }
            ctx.connection.execute(s.update().where(s.c.id == chosen.id).values(**values))
            ctx.audit("import_source", chosen.id, "UPDATE", None, values)
        elif account_hash and chosen.external_account_hash != account_hash:
            raise unprocessable(
                "source_account_mismatch", "選んだ取込元と、ファイルの口座番号が違います"
            )
        return chosen
    if found is None:
        raise unprocessable(
            "source_required",
            "この口座の取込元が登録されていません"
            if account_hash
            else "このファイルには口座番号がありません。取込元を選んでください",
            candidates=_candidates(ctx, statement, has_account=account_hash is not None),
            detected={
                "format": statement.format,
                "nature": statement.nature,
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


_NATURES = {
    "LEDGER": "口座の取込元を選んでください",
    "DETAIL": "利用明細の取込元を選んでください",
}


def _candidates(
    ctx: Context, statement: Statement, *, has_account: bool
) -> list[dict[str, object]]:
    """このファイルの取込元になり得るものと、同じ明細の件数。件数の多い順に並べる。"""
    s, x = schema.import_source, schema.source_line
    where = [s.c.nature == statement.nature]
    if has_account:
        where.append(s.c.external_account_hash.is_(None))
    found = ctx.connection.execute(select(s.c.id).where(*where).order_by(s.c.name)).scalars().all()
    keys = {k.identity_key for k in line_keys(statement.lines)}
    same = {
        source_id: sum(
            key in keys
            for key in ctx.connection.execute(
                select(x.c.identity_key).where(
                    x.c.source_id == source_id,
                    x.c.line_date >= statement.period_from.isoformat(),
                    x.c.line_date <= statement.period_to.isoformat(),
                )
            ).scalars()
        )
        for source_id in found
    }
    return [{"source_id": i, "same_count": same[i]} for i in sorted(found, key=lambda i: -same[i])]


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


@dataclass
class _Stored:
    # 新しい明細から作った取引
    created: list[str] = field(default_factory=list)
    # 店名や摘要を補った明細
    filled: list[str] = field(default_factory=list)
    # そのうち、相手の名前が変わった明細
    renamed: list[str] = field(default_factory=list)
    before_booking: int = 0


def _store_lines(
    ctx: Context,
    source: Row[Any],
    file_id: str,
    lines: Sequence[StatementLine],
    keys: Sequence[LineKey],
    known: dict[tuple[str, int], Row[Any]],
) -> _Stored:
    c, x = ctx.connection, schema.source_line
    stored = _Stored()
    fresh: list[tuple[str, StatementLine]] = []
    for line, key in zip(lines, keys, strict=True):
        existing = known.get((key.identity_key, key.occurrence_no))
        texts = {
            "counterparty_raw": line.counterparty,
            "counterparty_norm": normalize_or_none(line.counterparty),
            "description": line.description,
            "approval_no": line.approval_no,
            "terminal_id": line.terminal_id,
            "original_amount": line.original_amount,
            "original_currency": line.original_currency,
        }
        if existing is not None:
            line_id = existing.id
            old = existing._mapping
            # カードの店名は、店名の無い形式の決まり文句より優先する
            is_named = line.approval_no is not None and old["approval_no"] is None
            filled = {
                n: v
                for n, v in texts.items()
                if v and v != old[n] and (not old[n] or (is_named and n in _NAMES))
            }
            if filled:
                stored.filled.append(line_id)
            if "counterparty_norm" in filled:
                stored.renamed.append(line_id)
            if existing.state == "PENDING" and line.state == "CONFIRMED":
                filled["state"] = "CONFIRMED"
            if filled:
                c.execute(x.update().where(x.c.id == line_id).values(**filled))
            if existing.state == "SUPERSEDED" and line.state == "CONFIRMED":
                _restore(ctx, existing)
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
                    state=line.state,
                    **texts,
                )
            )
            fresh.append((line_id, line))
            if source.nature == "LEDGER":
                if line.line_date.isoformat() >= source.booking_started_on:
                    stored.created.append(transactions.create_for_line(ctx, line_id))
                else:
                    stored.before_booking += 1
        c.execute(
            schema.source_line_origin.insert().values(
                import_file_id=file_id,
                row_no=line.row_no,
                source_line_id=line_id,
                raw_json=json.dumps(list(line.raw), ensure_ascii=False),
            )
        )
    for line_id, line in fresh:
        _supersede(ctx, source.id, line_id, line)
    return stored


def _supersede(ctx: Context, source_id: str, line_id: str, line: StatementLine) -> None:
    """確定で日付や額が変わった利用を、確定後の明細に置き換える。どちらを先に取り込んでもよい。

    承認番号は使い回されるので、店名が同じで日付が近く、相手が 1 つに決まるときだけ置き換える。
    """
    if line.approval_no is None:
        return
    x = schema.source_line
    newer = x.alias()
    is_pending = line.state == "PENDING"
    replaced = select(newer.c.superseded_by_id).where(newer.c.superseded_by_id.is_not(None))
    # 確定した日から、確定の前の日を引いた日数
    days = func.julianday(x.c.line_date) - func.julianday(line.line_date.isoformat())
    passed = days if is_pending else -days
    rows = ctx.connection.execute(
        select(x).where(
            x.c.source_id == source_id,
            x.c.id != line_id,
            x.c.counterparty_norm.is_not_distinct_from(normalize_or_none(line.counterparty)),
            x.c.approval_no == line.approval_no,
            x.c.direction == line.direction,
            x.c.state == ("CONFIRMED" if is_pending else "PENDING"),
            x.c.id.not_in(replaced),
            passed.between(-EARLIER_DAYS, SETTLEMENT_DAYS),
        )
    ).all()
    if len(rows) != 1:
        return
    old_id, new_id_ = (line_id, rows[0].id) if is_pending else (rows[0].id, line_id)
    ctx.connection.execute(
        x.update().where(x.c.id == old_id).values(state="SUPERSEDED", superseded_by_id=new_id_)
    )
    transactions.move_link(ctx, old_id, new_id_)


def _restore(ctx: Context, line: Row[Any]) -> None:
    """置き換えた利用が、そのまま確定して届いたとき、置き換えを取り消す。"""
    x = schema.source_line
    other = ctx.connection.execute(select(x).where(x.c.id == line.superseded_by_id)).one()
    ctx.connection.execute(
        x.update().where(x.c.id == line.id).values(state="CONFIRMED", superseded_by_id=None)
    )
    if other.amount != line.amount:
        # 金額の合う支払いへの結び付けも、一緒に移してあった
        transactions.return_link(ctx, other.id, line.id)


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
