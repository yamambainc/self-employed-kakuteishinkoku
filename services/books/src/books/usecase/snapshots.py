"""締め、締めの解除、決算スナップショット。"""

from typing import Any, Literal

import closing_contract as contract
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found
from taxrules import RuleMissingError

from books.store import snapshots as store
from books.store import years
from books.store.snapshots import StoredSnapshot
from books.types.adjustments import ApplyInput
from books.types.closing import (
    CloseResult,
    ConsumptionTaxDifference,
    ReopenInput,
    ReopenResult,
    SnapshotInfo,
    SnapshotList,
    SnapshotVersion,
    TrialSnapshot,
)
from books.usecase import (
    apportionment,
    closing_content,
    consumption_tax,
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
    content: contract.ClosingContent, raw: bytes, row: StoredSnapshot | None = None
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
    c = ctx.connection
    row = store.insert(
        c,
        new_id(),
        year,
        contract_version=content.contract_version,
        content=raw,
        content_sha256=contract.digest(raw),
        created_at=now_utc(),
        actor=ctx.actor,
    )
    years.update_state(c, year, "CLOSED")
    years.insert_event(
        c, new_id(), year, "CLOSE", reason=None, actor=ctx.actor, occurred_at=now_utc()
    )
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
    c = ctx.connection
    store.withdraw(c, year, now_utc())
    years.update_state(c, year, "OPEN")
    years.insert_event(
        c, new_id(), year, "REOPEN", reason=data.reason, actor=ctx.actor, occurred_at=now_utc()
    )
    return ReopenResult(
        year=year, message="この決算をもとに作った申告の書類は、作り直す必要があります"
    )


def list_snapshots(ctx: Context, year: int) -> SnapshotList:
    """新しい版から順に返す。"""
    get_year(ctx, year)
    reasons = years.reopen_reasons(ctx.connection, year)
    difference = 0
    tax_difference = None
    items = []
    for row in store.registered(ctx.connection, year):
        content = contract.decode(row.content)
        if row.withdrawn_at is None:
            saved = sum(x.withheld_amount for x in content.withholdings)
            difference = receivables.withholdings(ctx, year).withheld_total - saved
            tax_difference = _tax_difference(ctx, content)
        items.append(
            SnapshotVersion(
                **_info(content, row.content, row).model_dump(),
                withdrawn_reason=next(
                    (
                        reason
                        for at, reason in reasons
                        if row.withdrawn_at and at >= row.withdrawn_at
                    ),
                    None,
                ),
                ledgers=store.ledgers(ctx.connection, row.id),
            )
        )
    return SnapshotList(
        items=items,
        withholding_difference_amount=difference,
        consumption_tax_difference=tax_difference,
    )


def _tax_difference(
    ctx: Context, content: contract.ClosingContent
) -> ConsumptionTaxDifference | None:
    """締めた額と、今の計算の額。どちらかの額が無いか、同じなら None。"""
    closed = content.consumption_tax.annual_amount
    if closed is None:
        return None
    outcome = consumption_tax.calculate(ctx, get_year(ctx, content.year))
    if outcome is None or outcome.result is None:
        return None
    current = outcome.result.totals.annual
    if current == closed:
        return None
    return ConsumptionTaxDifference(closed_annual_amount=closed, current_annual_amount=current)


def current_snapshot(ctx: Context, year: int) -> SnapshotInfo:
    get_year(ctx, year)
    row = store.current(ctx.connection, year)
    if row is None:
        raise Problem(404, "no_current_snapshot", f"{year} 年分は締めていません")
    return _info(contract.decode(row.content), row.content, row)


def get_snapshot(ctx: Context, snapshot_id: str) -> SnapshotInfo:
    row = _snapshot(ctx, snapshot_id)
    return _info(contract.decode(row.content), row.content, row)


def get_content(ctx: Context, snapshot_id: str) -> bytes:
    return _snapshot(ctx, snapshot_id).content


def _snapshot(ctx: Context, snapshot_id: str) -> StoredSnapshot:
    row = store.find(ctx.connection, snapshot_id)
    if row is None:
        raise not_found("決算スナップショット")
    return row
