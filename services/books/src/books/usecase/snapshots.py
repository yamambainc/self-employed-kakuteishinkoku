"""締め、締めの解除、決算スナップショット。"""

from typing import Any, Literal

import closing_contract as contract
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found
from sqlalchemy import Row, func, select
from taxrules import RuleMissingError

from books.store import schema
from books.types.adjustments import ApplyInput
from books.types.closing import (
    CloseResult,
    ReopenInput,
    ReopenResult,
    SavedLedger,
    SnapshotInfo,
    SnapshotList,
    SnapshotVersion,
    TrialSnapshot,
)
from books.usecase import (
    apportionment,
    closing_content,
    consumption_tax_settlement,
    depreciation,
    receivables,
)
from books.usecase.closing import check, unusable_lines
from books.usecase.context import Context
from books.usecase.years import get_year, list_years, year_closed


def _content(
    ctx: Context,
    year: int,
    kind: Literal["FINAL", "TRIAL"],
    posted: Any,
) -> contract.ClosingContent:
    """作る側の検査に合わない内容は、作らない。"""
    content = closing_content.build(ctx, year, kind, posted)
    problems = contract.find_problems(content)
    if kind == "FINAL":
        problems += contract.find_final_problems(content)
    if problems:
        code = "trial_not_available" if kind == "TRIAL" else "closing_blocked"
        raise conflict(code, "決算の金額が食い違っています", reasons=problems)
    return content


def _info(
    content: contract.ClosingContent, raw: bytes, row: Row[Any] | None = None
) -> SnapshotInfo:
    return SnapshotInfo(
        id=row.id if row else None,
        year=content.year,
        kind=content.kind,
        revision=row.revision if row else None,
        contract_version=content.contract_version,
        content_sha256=contract.digest(raw),
        created_at=row.created_at if row else None,
        withdrawn_at=row.withdrawn_at if row else None,
        income_before_deductions_amount=(content.income_statement.income_before_deductions_amount),
    )


def trial(ctx: Context, year: int) -> tuple[TrialSnapshot, bytes]:
    """登録していない決算の仕訳を、登録したものとみなして作る。書き込みは、呼ぶ側で取り消す。"""
    fiscal_year = get_year(ctx, year)
    if fiscal_year.state == "CLOSED":
        raise conflict(
            "trial_not_available",
            "締めた年分です。確定した決算を使ってください",
            reasons=["締めてある"],
        )
    if unusable := unusable_lines(ctx, fiscal_year):
        raise conflict(
            "trial_not_available",
            "申告の種類で使えない科目に、残高があります",
            reasons=unusable,
        )
    before = check(ctx, year)
    posted = closing_content.bookkeeping(ctx, year)
    notes = []
    for name, plan, apply in (
        ("減価償却", depreciation.plan, depreciation.apply),
        ("家事按分", apportionment.plan, apportionment.apply),
        # 按分の後の仕入から計算するので、最後にする
        ("消費税", consumption_tax_settlement.plan, consumption_tax_settlement.apply),
    ):
        planned = plan(ctx, year)
        if any(p.code == "consumption_tax_stopped" for p in planned.problems):
            continue
        if planned.problems:
            raise conflict(
                "trial_not_available",
                f"{name}を計算できません",
                reasons=[p.message for p in planned.problems],
            )
        if planned.status in ("MISSING", "STALE"):
            apply(ctx, year, ApplyInput(expected_input_hash=planned.input_hash))
            notes.append(f"{name}の仕訳を、計算どおりに登録したものとして含めた")
    notes += [f"{x.name}：{x.message}" for x in before.items if x.status == "BLOCKER"]
    try:
        content = _content(ctx, year, "TRIAL", posted)
    except RuleMissingError as error:
        raise conflict(
            "trial_not_available", "税マスタの値が足りません", reasons=[str(error)]
        ) from error
    raw = contract.encode(content)
    return TrialSnapshot(**_info(content, raw).model_dump(), trial_notes=notes), raw


def close(ctx: Context, year: int) -> CloseResult:
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    result = check(ctx, year)
    if not result.can_close:
        blockers = [x for x in result.items if x.status == "BLOCKER"]
        raise conflict(
            "closing_blocked",
            f"締められない条件が {len(blockers)} 件残っています",
            blockers=[x.model_dump() for x in blockers],
        )
    content = _content(ctx, year, "FINAL", closing_content.bookkeeping(ctx, year))
    raw = contract.encode(content)
    c, s, y = ctx.connection, schema.closing_snapshot, schema.fiscal_year
    last = c.execute(select(func.max(s.c.revision)).where(s.c.year == year)).scalar()
    snapshot_id = new_id()
    c.execute(
        s.insert().values(
            id=snapshot_id,
            year=year,
            revision=(last or 0) + 1,
            contract_version=content.contract_version,
            content=raw,
            content_sha256=contract.digest(raw),
            created_at=now_utc(),
            actor=ctx.actor,
        )
    )
    c.execute(y.update().where(y.c.year == year).values(state="CLOSED"))
    _event(ctx, year, "CLOSE", None)
    row = c.execute(select(s).where(s.c.id == snapshot_id)).one()
    return CloseResult(snapshot=_info(content, raw, row))


def reopen(ctx: Context, year: int, data: ReopenInput) -> ReopenResult:
    if get_year(ctx, year).state == "OPEN":
        raise conflict("year_open", f"{year} 年分は締めていません")
    later = [y.year for y in list_years(ctx).items if y.year > year and y.state == "CLOSED"]
    if later:
        raise conflict(
            "later_year_closed",
            f"先に、{max(later)} 年分の締めを解除してください",
            years=later,
        )
    c, s, y = ctx.connection, schema.closing_snapshot, schema.fiscal_year
    c.execute(
        s.update()
        .where(s.c.year == year, s.c.withdrawn_at.is_(None))
        .values(withdrawn_at=now_utc())
    )
    c.execute(y.update().where(y.c.year == year).values(state="OPEN"))
    _event(ctx, year, "REOPEN", data.reason)
    return ReopenResult(
        year=year, message="この決算をもとに作った申告の書類は、作り直す必要があります"
    )


def _event(ctx: Context, year: int, kind: str, reason: str | None) -> None:
    ctx.connection.execute(
        schema.fiscal_year_event.insert().values(
            id=new_id(),
            year=year,
            kind=kind,
            reason=reason,
            actor=ctx.actor,
            occurred_at=now_utc(),
        )
    )


def list_snapshots(ctx: Context, year: int) -> SnapshotList:
    """新しい版から順に返す。"""
    get_year(ctx, year)
    s, g, e = schema.closing_snapshot, schema.closing_ledger, schema.fiscal_year_event
    c = ctx.connection
    rows = c.execute(select(s).where(s.c.year == year).order_by(s.c.revision.desc())).all()
    reasons = {
        r.occurred_at: r.reason
        for r in c.execute(select(e).where(e.c.year == year, e.c.kind == "REOPEN"))
    }
    difference = 0
    items = []
    for row in rows:
        content = contract.decode(row.content)
        if row.withdrawn_at is None:
            saved = sum(x.withheld_amount for x in content.withholdings)
            difference = receivables.withholdings(ctx, year).withheld_total - saved
        ledgers = c.execute(
            select(g).where(g.c.snapshot_id == row.id).order_by(g.c.name, g.c.format)
        )
        items.append(
            SnapshotVersion(
                **_info(content, row.content, row).model_dump(),
                withdrawn_reason=next(
                    (
                        reason
                        for at, reason in sorted(reasons.items())
                        if row.withdrawn_at and at >= row.withdrawn_at
                    ),
                    None,
                ),
                ledgers=[
                    SavedLedger(name=x.name, format=x.format, document_id=x.document_id)
                    for x in ledgers
                ],
            )
        )
    return SnapshotList(items=items, withholding_difference_amount=difference)


def current_snapshot(ctx: Context, year: int) -> SnapshotInfo:
    get_year(ctx, year)
    s = schema.closing_snapshot
    row = ctx.connection.execute(
        select(s).where(s.c.year == year, s.c.withdrawn_at.is_(None))
    ).one_or_none()
    if row is None:
        raise Problem(404, "no_current_snapshot", f"{year} 年分は締めていません")
    return _info(contract.decode(row.content), row.content, row)


def get_snapshot(ctx: Context, snapshot_id: str) -> SnapshotInfo:
    row = _snapshot(ctx, snapshot_id)
    return _info(contract.decode(row.content), row.content, row)


def get_content(ctx: Context, snapshot_id: str) -> bytes:
    return bytes(_snapshot(ctx, snapshot_id).content)


def _snapshot(ctx: Context, snapshot_id: str) -> Row[Any]:
    s = schema.closing_snapshot
    row = ctx.connection.execute(select(s).where(s.c.id == snapshot_id)).one_or_none()
    if row is None:
        raise not_found("決算スナップショット")
    return row
