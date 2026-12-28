"""明細のファイルの検証、重複の照合、取込。"""

import hashlib
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from service_platform.clock import now_utc
from service_platform.files import Received
from service_platform.ids import new_id
from service_platform.problems import conflict, unprocessable

from books.adapters.adapter import Match
from books.adapters.errors import InvalidFile
from books.adapters.registry import StatementFormat
from books.domain.coverage import (
    DAY,
    Coverage,
    balance_after,
    bridged,
    conflicting_days,
    missing_periods,
)
from books.domain.names import normalize_or_none
from books.domain.statement import (
    Direction,
    LineKey,
    LineState,
    Nature,
    Statement,
    StatementLine,
    line_keys,
)
from books.store import documents as stored_documents
from books.store import imports as store
from books.store import source_lines
from books.store import sources as stored_sources
from books.store.source_lines import KnownLine, NewLine
from books.store.sources import StoredSource
from books.types.imports import ImportPage, ImportResult
from books.types.sources import ImportSource, ImportSourcePatch, Period
from books.usecase import documents, sources, suggestions, transactions
from books.usecase.context import Context
from books.usecase.statement_periods import periods

# カードの利用が、確定するまでに変わり得る日数
SETTLEMENT_DAYS = 60
# 確定した日が、確定の前の日より早くなり得る日数
EARLIER_DAYS = 3
type Known = dict[tuple[str, int], KnownLine]
_NAMES = ("counterparty_raw", "counterparty_norm", "description")


def read(content: bytes, code: str | None) -> tuple[StatementFormat, Statement]:
    """形式を決めて読む。データベースは見ない。"""
    chosen = _choose(content, code)
    try:
        return chosen, chosen.adapter.parse(content)
    except InvalidFile as error:
        raise unprocessable(
            "invalid_file",
            "ファイルの内容が正しくないため、取り込めません",
            [(f"/rows/{no}" if no else "/file", reason) for no, reason in error.errors[:50]],
        ) from None


def _choose(content: bytes, code: str | None) -> StatementFormat:
    if code is not None:
        found = StatementFormat.find(code)
        if found is None:
            raise unprocessable("unsupported_format", "対応していない形式です")
        return found
    matches = {f: f.adapter.detect(content) for f in StatementFormat}
    certain = [f for f, m in matches.items() if m == Match.YES]
    if len(certain) == 1:
        return certain[0]
    possible = [f for f, m in matches.items() if m != Match.NO]
    if possible:
        raise unprocessable(
            "ambiguous_format",
            "形式を 1 つに決められません。形式を選んでください",
            formats=[{"code": f.value, "name": f.adapter.label} for f in possible],
        )
    raise unprocessable("unsupported_format", "対応していない形式のファイルです")


def run(
    ctx: Context,
    received: Received,
    statement_format: StatementFormat,
    statement: Statement,
    source_id: str | None,
    *,
    dry_run: bool,
) -> ImportResult:
    source = _find_source(ctx, statement, statement_format, source_id)
    if stored_documents.is_imported(ctx.connection, received.sha256):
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
    )
    if source.nature == Nature.LEDGER:
        # 利用明細は、後から行が増えたり、確定で額が変わったりする。残高も動かさない
        _check_conflicts(covered, known, new, keys)
        _check_continuity(covered, known, new, statement)

    document_id = documents.insert_file(ctx, received, kind="IMPORT_FILE", received_as="ELECTRONIC")
    file_id = new_id()
    new_count = sum(1 for k in keys if (k.identity_key, k.occurrence_no) not in known)
    store.insert(
        ctx.connection,
        file_id,
        statement,
        format_code=statement_format.value,
        source_id=source.id,
        document_id=document_id,
        new_count=new_count,
        duplicate_count=len(keys) - new_count,
        imported_at=now_utc(),
        actor=ctx.actor,
    )
    stored = _store_lines(ctx, source, file_id, statement.lines, keys, known)
    linked = transactions.auto_link(ctx, source.parent_source_id or source.id)
    # 店名が分かった取引にも、ルールを使う。仕訳済みの取引は変えない
    renamed = transactions.unposted_of(ctx, stored.renamed)
    posted = suggestions.auto_post(ctx, [*stored.created, *renamed])
    return ImportResult(
        import_id=None if dry_run else file_id,
        format=statement_format.value,
        format_name=statement_format.adapter.label,
        source_id=source.id,
        source_name=source.name,
        period=Period(start=statement.period_from, end=statement.period_to),
        checks=list(statement.checks),
        new_count=new_count,
        duplicate_count=len(keys) - new_count,
        filled_count=len(stored.filled),
        auto_posted_count=posted,
        auto_linked_count=linked,
        pending_count=sum(x.state == LineState.PENDING for x in statement.lines),
        before_booking_count=stored.before_booking,
        missing_periods=periods(
            missing_periods(bridged([*covered, new])) if source.nature == Nature.LEDGER else []
        ),
    )


def change_source(ctx: Context, source_id: str, patch: ImportSourcePatch) -> ImportSource:
    """取込元を変える。取引を作り始める日を早めたら、抜けていた取引を作る。"""
    sources.update_source(ctx, source_id, patch)
    created = transactions.create_for_lines(ctx, sources.unbooked_lines(ctx, source_id))
    suggestions.auto_post(ctx, created)
    return sources.get_source(ctx, source_id)


def _find_source(
    ctx: Context, statement: Statement, statement_format: StatementFormat, source_id: str | None
) -> StoredSource:
    adapter = statement_format.adapter
    c = ctx.connection
    account_hash = (
        hashlib.sha256(statement.account_identity.encode()).hexdigest()
        if statement.account_identity
        else None
    )
    found = stored_sources.find_by_account(c, account_hash) if account_hash else None
    if source_id is not None:
        chosen = stored_sources.find(c, source_id)
        if chosen is None:
            raise unprocessable(
                "source_required",
                "取込元を選んでください",
                [("/source_id", "登録していない取込元です")],
            )
        if chosen.nature != adapter.nature:
            raise unprocessable(
                "source_nature_mismatch",
                "選んだ取込元の種類が、このファイルと合いません",
                [("/source_id", _NATURES[adapter.nature])],
            )
        if account_hash and chosen.external_account_hash is None and found is None:
            # 口座番号の無い形式で登録した取込元。残高のつながりは、この後の検査で確かめる
            values = {
                "external_account_hash": account_hash,
                "account_label": statement.account_label,
            }
            stored_sources.update(c, chosen.id, values)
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
            candidates=_candidates(
                ctx, statement, adapter.nature, has_account=account_hash is not None
            ),
            detected={
                "format": statement_format.value,
                "nature": adapter.nature,
                "format_name": adapter.label,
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
    Nature.LEDGER: "口座の取込元を選んでください",
    Nature.DETAIL: "利用明細の取込元を選んでください",
}


def _candidates(
    ctx: Context, statement: Statement, nature: Nature, *, has_account: bool
) -> list[dict[str, object]]:
    """このファイルの取込元になり得るものと、同じ明細の件数。件数の多い順に並べる。"""
    c = ctx.connection
    found = [
        x.id
        for x in stored_sources.registered(c)
        if x.nature == nature and not (has_account and x.external_account_hash)
    ]
    keys = {k.identity_key for k in line_keys(statement.lines)}
    start, end = statement.period_from, statement.period_to
    same = {i: sum(k in keys for k in source_lines.identity_keys(c, i, start, end)) for i in found}
    return [{"source_id": i, "same_count": same[i]} for i in sorted(found, key=lambda i: -same[i])]


def _known_lines(ctx: Context, source_id: str) -> Known:
    return {
        (x.identity_key, x.occurrence_no): x for x in source_lines.known(ctx.connection, source_id)
    }


def _check_conflicts(
    covered: Sequence[Coverage],
    known: Known,
    new: Coverage,
    keys: Sequence[LineKey],
) -> None:
    old_days: dict[date, set[LineKey]] = defaultdict(set)
    for r in known.values():
        old_days[r.line_date].add(LineKey(r.line_date, r.identity_key, r.occurrence_no))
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
    known: Known,
    new: Coverage,
    statement: Statement,
) -> None:
    """取込済みの期間とつながる所で、残高が合うこと。"""
    if statement.opening_amount is None:
        return
    old_totals: dict[date, int] = defaultdict(int)
    for r in known.values():
        old_totals[r.line_date] += r.amount if r.direction == Direction.IN else -r.amount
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
    source: StoredSource,
    file_id: str,
    lines: Sequence[StatementLine],
    keys: Sequence[LineKey],
    known: Known,
) -> _Stored:
    c = ctx.connection
    stored = _Stored()
    fresh: list[NewLine] = []
    booked: list[str] = []
    origins: list[tuple[int, str, Sequence[str]]] = []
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
            old = existing.texts
            # カードの店名は、店名の無い形式の決まり文句より優先する
            is_named = line.approval_no is not None and old["approval_no"] is None
            filled: dict[str, Any] = {
                n: v
                for n, v in texts.items()
                if v and v != old[n] and (not old[n] or (is_named and n in _NAMES))
            }
            if filled:
                stored.filled.append(line_id)
            if "counterparty_norm" in filled:
                stored.renamed.append(line_id)
            if existing.state == LineState.PENDING and line.state == LineState.CONFIRMED:
                filled["state"] = LineState.CONFIRMED
            if filled:
                source_lines.update(c, line_id, filled)
            if existing.state == "SUPERSEDED" and line.state == LineState.CONFIRMED:
                _restore(ctx, existing)
        else:
            line_id = new_id()
            fresh.append(NewLine(line_id, line, key, texts))
            if source.nature == Nature.LEDGER:
                # 口座とカードには、必ず取引を作り始める日がある
                assert source.booking_started_on is not None
                if line.line_date >= source.booking_started_on:
                    booked.append(line_id)
                else:
                    stored.before_booking += 1
        origins.append((line.row_no, line_id, line.raw))
    if fresh:
        source_lines.insert(c, source.id, fresh)
    store.insert_origins(c, file_id, origins)
    stored.created = transactions.create_for_lines(ctx, booked)
    # 同じ承認番号の明細がほかに無ければ、置き換える相手も無い
    numbers = Counter(x.approval_no for x in lines)
    numbers.update({x.texts["approval_no"] for x in known.values()})
    for new in fresh:
        if numbers[new.line.approval_no] > 1:
            _supersede(ctx, source.id, new.id, new.line)
    return stored


def _supersede(ctx: Context, source_id: str, line_id: str, line: StatementLine) -> None:
    """確定で日付や額が変わった利用を、確定後の明細に置き換える。どちらを先に取り込んでもよい。

    承認番号は使い回されるので、店名が同じで日付が近く、相手が 1 つに決まるときだけ置き換える。
    """
    if line.approval_no is None:
        return
    c = ctx.connection
    found = source_lines.counterparts(
        c,
        source_id,
        line_id,
        line,
        normalize_or_none(line.counterparty),
        earlier_days=EARLIER_DAYS,
        settlement_days=SETTLEMENT_DAYS,
    )
    if len(found) != 1:
        return
    old_id, new_id_ = (
        (line_id, found[0]) if line.state == LineState.PENDING else (found[0], line_id)
    )
    source_lines.update(c, old_id, {"state": "SUPERSEDED", "superseded_by_id": new_id_})
    transactions.move_link(ctx, old_id, new_id_)


def _restore(ctx: Context, line: KnownLine) -> None:
    """置き換えた利用が、そのまま確定して届いたとき、置き換えを取り消す。"""
    # 置き換えられた明細は、必ず置き換えた明細を指す
    assert line.superseded_by_id is not None
    other = source_lines.find_known(ctx.connection, line.superseded_by_id)
    source_lines.update(
        ctx.connection, line.id, {"state": LineState.CONFIRMED, "superseded_by_id": None}
    )
    if other.amount != line.amount:
        # 金額の合う支払いへの結び付けも、一緒に移してあった
        transactions.return_link(ctx, other.id, line.id)


def history(ctx: Context, cursor: str | None, limit: int) -> ImportPage:
    """取込の履歴を、新しい順に返す。"""
    return store.history(ctx.connection, cursor, limit)
