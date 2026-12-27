"""申告の確定の前の検査、確定、確定の解除。"""

from collections.abc import Iterator
from datetime import timedelta

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.checks import CheckItem, Checks
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict
from sqlalchemy import select

from filing.store import schema
from filing.usecase import calculation, closings, form_values, inputs, reports
from filing.usecase.context import Context
from filing.usecase.values import ReasonInput
from filing.usecase.years import FilingYear, finalized, get_year, list_years

# 利用者が確認しなければ、確定できない条件
PREVIOUS_CLOSING = "previous_closing_outdated"
STATUS_NAMES: dict[closings.Status, str] = {
    "NOT_IMPORTED": "取り込んでいない",
    "UP_TO_DATE": "最新",
    "UP_TO_DATE_SAME_CONTENT": "最新（締め直したが内容は同じ）",
    "NEWER_AVAILABLE": "新しい決算がある",
    "WITHDRAWN": "決算がやり直し中",
    "NOT_FOUND": "決算サービスに無い決算",
    "TRIAL_CURRENT": "今の帳簿と同じ試算",
    "TRIAL_OUTDATED": "帳簿が変わった",
    "FINAL_AVAILABLE": "確定した決算がある",
    "UNKNOWN": "確認できない",
}
# 優良な電子帳簿で、取引から入力までに通常かかる期間（2 か月と 7 営業日）を、長めに見た日数
_ENTRY_DAYS = 75
_WITHOUT_CERTIFICATE = ("SINGLE_PARENT", "WIDOW", "WORKING_STUDENT", "DISABLED")


class FinalizationCheck(Output):
    year: int
    can_finalize: bool
    items: list[CheckItem]
    # 利用者が確認すれば、確定できるもの
    acknowledgements: list[CheckItem]


class FinalizeInput(Input):
    # 確認した acknowledgements の code
    acknowledged: list[str] = Field(default=[], max_length=10)


class UnfinalizeInput(ReasonInput):
    pass


class FinalizeResult(Output):
    filing_year: FilingYear


class Statuses(Output):
    """決算サービスに問い合わせた、照合の結果。"""

    current: closings.Status
    # 前の年分。無ければ空
    previous: closings.Status | None


def previous_year(ctx: Context, year: int) -> int | None:
    years = [y.year for y in list_years(ctx).items if y.year < year]
    return max(years, default=None)


# 確定の前の検査


def check(ctx: Context, year: int, statuses: Statuses) -> FinalizationCheck:
    filing_year = get_year(ctx, year)
    found, acknowledgements = Checks(), Checks()
    link = f"/filing/years/{year}"
    _closing(ctx, year, statuses, found, link)
    _confirmations(ctx, year, found, link)
    _calculation(ctx, year, found, link)
    earlier = [y.year for y in list_years(ctx).items if y.year < year and y.state == "OPEN"]
    found.add(
        "previous_year_open",
        "前の年分の確定",
        len(earlier),
        "、".join(f"{y} 年分" for y in earlier) + "を先に確定してください",
        f"/filing/years/{earlier[0]}?tab=finalize" if earlier else None,
        passed="済み",
    )
    if statuses.previous:
        acknowledgements.add(
            PREVIOUS_CLOSING,
            "前の年分の決算",
            int(statuses.previous not in closings.LATEST),
            f"決算サービスとの照合の結果は「{STATUS_NAMES[statuses.previous]}」です。"
            "前の年分から繰り越した損失が、古い額のままのことがあります",
            f"/filing/years/{previous_year(ctx, year)}",
            passed="最新",
            is_notice=True,
        )
    return FinalizationCheck(
        year=year,
        can_finalize=filing_year.state == "OPEN" and not found.blockers,
        items=found.ordered(),
        acknowledgements=[x for x in acknowledgements.items if x.count],
    )


def _closing(ctx: Context, year: int, statuses: Statuses, found: Checks, link: str) -> None:
    imported = closings.imported(ctx, year)
    found.add(
        "closing_not_final",
        "取り込んだ決算",
        int(imported is None or imported.kind != "FINAL"),
        "確定した決算を取り込んでください",
        f"{link}?tab=closing",
        passed=f"確定 版 {imported.revision}" if imported else "",
    )
    if imported is None or imported.kind != "FINAL":
        return
    found.add(
        "closing_not_latest",
        "決算サービスとの照合",
        int(statuses.current not in closings.LATEST),
        f"照合の結果は「{STATUS_NAMES[statuses.current]}」です",
        f"{link}?tab=closing",
        passed=STATUS_NAMES[statuses.current],
    )


def _confirmations(ctx: Context, year: int, found: Checks, link: str) -> None:
    items = calculation.confirmations_of(ctx, year).items
    missing = [x.question for x in items if x.answer is None]
    found.add(
        "unanswered_confirmations",
        "利用者への確認",
        len(missing),
        "未回答：" + "、".join(missing),
        f"{link}?tab=inputs",
        passed="すべて回答済み",
    )
    refused = [x for x in items if x.answer is not None and x.is_blocking]
    found.add(
        "confirmation_conflict",
        "対応していないもの",
        len(refused),
        "このままでは申告できない答えがあります：" + "、".join(x.question for x in refused),
        f"{link}?tab=inputs",
        passed="ありません",
    )


def _calculation(ctx: Context, year: int, found: Checks, link: str) -> None:
    try:
        calculated = calculation.run(ctx, year)
    except Problem as error:
        reasons = [detail for _, detail in error.errors] or [error.title]
        found.add(
            "not_calculable", "税額の計算", len(reasons), "、".join(reasons), f"{link}?tab=inputs"
        )
        return
    problems = [p.message for p in calculated.result.problems]
    found.add(
        "verification_failed",
        "検算",
        len(problems),
        "、".join(problems),
        f"{link}?tab=calculation",
        passed="一致",
    )
    missing: list[str] = []
    unavailable: list[str] = []
    for report in reports.names(calculated.closing.return_type):
        try:
            missing += reports.build(calculated, report, "FINAL").rendered.missing
        except Problem as error:
            unavailable.append(error.title)
    balance = calculated.content.consumption_tax.balance_amount
    is_refund = bool(calculated.result.settlement.refundable) or (balance or 0) < 0
    missing += form_values.missing_refund_account(calculated.inputs, is_refund=is_refund)
    found.add(
        "required_fields_missing",
        "書類の必須の欄",
        len(missing),
        "、".join(missing),
        f"{link}?tab=inputs",
        passed="そろっています",
    )
    found.add("form_not_available", "書類の様式", len(unavailable), "、".join(unavailable))
    for code, name, message, place in _notices(ctx, calculated):
        found.add(code, name, 1, message, f"{link}?tab={place}", is_notice=True)


def _notices(ctx: Context, found: calculation.Calculated) -> Iterator[tuple[str, str, str, str]]:
    """示すだけで、確定を妨げないこと。code、名前、文、直す段階。"""
    content, settings = found.content, found.settings
    is_white = content.settings.return_type == "WHITE"
    shown = calculation.conditions(ctx, found)
    if short := [c.name for c in shown if c.status == "MISSING"]:
        yield (
            "blue_deduction_conditions",
            "青色申告特別控除",
            f"控除の額を上げられる条件があります：{'、'.join(short)}",
            "calculation",
        )
    if is_white and settings.electronic_books != "NONE":
        yield (
            "electronic_books_unused",
            "電子帳簿の設定",
            "白色申告なので、控除の額には影響しません",
            "settings",
        )
    first = content.bookkeeping.first_posted_at
    limit = content.period.start + timedelta(days=_ENTRY_DAYS)
    if settings.electronic_books == "SUPERIOR" and first and first[:10] > limit.isoformat():
        yield (
            "electronic_books_late",
            "優良な電子帳簿",
            "最初の仕訳の入力が年の始めから遅れています。要件に合うか確かめてください",
            "settings",
        )
    if content.consumption_tax.status == "NOT_CALCULATED":
        yield (
            "consumption_tax_not_calculated",
            "消費税の申告書",
            "決算で消費税の計算が止まっているので、消費税の申告書は作れません",
            "closing",
        )
    elif (
        content.consumption_tax.status == "EXEMPT" and not content.consumption_tax.liability_checked
    ):
        yield (
            "tax_liability_unchecked",
            "消費税の納税義務",
            "免税でよいかを判定していません。消費税の申告が要らないか確かめてください",
            "closing",
        )
    if (
        any(x.kind == "REAL_ESTATE" for x in found.inputs.other_incomes)
        and content.settings.other_taxable_sales == "NONE"
    ):
        yield (
            "other_taxable_sales",
            "帳簿に無い課税売上げ",
            "不動産所得がありますが、決算では「なし」と答えています。決算の画面で確かめてください",
            "closing",
        )
    listed = inputs.list_inputs(ctx, found.year)
    bare = [
        x
        for x in listed.items
        if x.input.type == "DEDUCTION"
        and x.input.kind not in _WITHOUT_CERTIFICATE
        and not x.documents
    ]
    if bare:
        yield (
            "certificates_missing",
            "控除証明書",
            f"ファイルを付けていない控除が {len(bare)} 件あります",
            "inputs",
        )
    if listed.outdated_input_ids or listed.suggestions:
        yield (
            "disposals_changed",
            "固定資産の売却",
            "決算の固定資産の売却と、登録した譲渡所得が合っていません",
            "inputs",
        )
    for x in found.result.confirmations:
        yield (x.code, "確かめること", x.message, "inputs")


# 確定


def finalize(ctx: Context, year: int, data: FinalizeInput, statuses: Statuses) -> FinalizeResult:
    if get_year(ctx, year).state == "FINALIZED":
        raise finalized(year)
    checked = check(ctx, year, statuses)
    if not checked.can_finalize:
        raise conflict(
            "finalization_blocked",
            "確定できない条件が残っています",
            blockers=[x.model_dump() for x in checked.items if x.status == "BLOCKER"],
        )
    if left := [x for x in checked.acknowledgements if x.code not in data.acknowledged]:
        raise conflict(
            "acknowledgement_required",
            "確認が要る条件があります",
            acknowledgements=[x.model_dump() for x in left],
        )
    calculated = calculation.run(ctx, year)
    c, now, run_id = ctx.connection, now_utc(), new_id()
    c.execute(
        schema.calculation_run.insert().values(
            id=run_id,
            year=year,
            closing_import_id=calculated.closing.id,
            input_hash=calculated.input_hash,
            input_json=calculated.input_json,
            result_json=calculated.result_json,
            created_at=now,
            actor=ctx.actor,
        )
    )
    _record_losses(ctx, calculated, run_id, now)
    _event(ctx, year, "FINALIZE", None, calculated.closing.id, run_id, now)
    y = schema.filing_year
    c.execute(y.update().where(y.c.year == year).values(state="FINALIZED"))
    return FinalizeResult(filing_year=get_year(ctx, year))


def _event(
    ctx: Context, year: int, kind: str, reason: str | None, import_id: str, run_id: str, now: str
) -> None:
    ctx.connection.execute(
        schema.filing_year_event.insert().values(
            id=new_id(),
            year=year,
            kind=kind,
            reason=reason,
            closing_import_id=import_id,
            calculation_run_id=run_id,
            actor=ctx.actor,
            occurred_at=now,
        )
    )


def _record_losses(ctx: Context, found: calculation.Calculated, run_id: str, now: str) -> None:
    """差し引いた額と、翌年に繰り越す損失を残す。"""
    c, x, u = ctx.connection, schema.loss_carryover, schema.loss_carryover_usage
    uses = found.result.after_carryover.uses
    for source, use in zip(found.losses, uses, strict=True):
        if not use.used:
            continue
        # 前の年分はすべて確定しているので、どの損失にも行がある
        assert source.row_id is not None
        c.execute(
            u.insert().values(
                id=new_id(),
                loss_carryover_id=source.row_id,
                used_year=found.year,
                amount=use.used,
                calculation_run_id=run_id,
            )
        )
    # この年分の損失は、計算の結果に置き換える
    entered = c.execute(
        select(x.c.id).where(x.c.origin_year == found.year, x.c.voided_at.is_(None))
    ).scalars()
    for loss_id in list(entered):
        c.execute(x.update().where(x.c.id == loss_id).values(voided_at=now))
        ctx.audit("loss_carryover", loss_id, "VOID", None, {"calculation_run_id": run_id})
    for loss in found.result.new_losses:
        c.execute(
            x.insert().values(
                id=new_id(),
                origin_year=loss.origin_year,
                kind=loss.kind.value,
                origin_return_type=loss.origin_return_type.value,
                amount=loss.amount,
                source="CALCULATED",
                calculation_run_id=run_id,
                created_at=now,
                actor=ctx.actor,
            )
        )


def unfinalize(ctx: Context, year: int, data: UnfinalizeInput) -> FinalizeResult:
    if get_year(ctx, year).state != "FINALIZED":
        raise conflict("filing_not_finalized", f"{year} 年分の申告は確定していません")
    later = [y.year for y in list_years(ctx).items if y.year > year and y.state == "FINALIZED"]
    if later:
        raise conflict(
            "later_year_finalized",
            "後の年分の申告が確定しています。新しい年分から順に解除してください",
            years=later,
        )
    event = reports.latest_event(ctx.connection, year)
    assert event is not None
    c, now, y = ctx.connection, now_utc(), schema.filing_year
    c.execute(y.update().where(y.c.year == year).values(state="OPEN"))
    for table in (schema.loss_carryover_usage, schema.loss_carryover):
        c.execute(
            table.update()
            .where(
                table.c.calculation_run_id == event.calculation_run_id, table.c.voided_at.is_(None)
            )
            .values(voided_at=now)
        )
    _event(
        ctx,
        year,
        "UNFINALIZE",
        data.reason,
        event.closing_import_id,
        event.calculation_run_id,
        now,
    )
    return FinalizeResult(filing_year=get_year(ctx, year))
