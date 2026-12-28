"""締めの前の検査、締め、締めの解除、決算スナップショット。"""

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

import closing_contract as contract
from pydantic import Field
from service_platform.api import Input, Output
from service_platform.checks import CheckItem, Checks
from service_platform.clock import now_utc, today_jst
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found
from sqlalchemy import Row, exists, func, select
from taxrules import RuleMissingError

from books.store import schema
from books.types.adjustments import ApplyInput
from books.types.sources import SourceLineQuery, StatementGapList
from books.types.transactions import TransactionQuery
from books.types.years import FiscalYear
from books.usecase import (
    apportionment,
    asset_candidates,
    assets,
    balances,
    closing_content,
    confirmations,
    consumption_tax,
    depreciation,
    details,
    integrity,
    receivables,
    reports,
    sources,
    statement_periods,
    transactions,
)
from books.usecase.context import Context
from books.usecase.years import get_year, list_years, year_closed


class ClosingCheck(Output):
    year: int
    can_close: bool
    items: list[CheckItem]


class CloseInput(Input):
    pass


class ReopenInput(Input):
    reason: str = Field(min_length=1, max_length=200)


class SnapshotInfo(Output):
    # TRIAL では、id、revision、created_at を空にする
    id: str | None
    year: int
    kind: Literal["FINAL", "TRIAL"]
    revision: int | None
    contract_version: str
    content_sha256: str
    created_at: str | None
    withdrawn_at: str | None
    # 控除前の所得
    income_before_deductions_amount: int


class SavedLedger(Output):
    name: str
    format: Literal["pdf", "csv"]
    document_id: str


class SnapshotVersion(SnapshotInfo):
    # 締めを解除した理由
    withdrawn_reason: str | None
    ledgers: list[SavedLedger]


class SnapshotList(Output):
    items: list[SnapshotVersion]
    # 締めた後に、源泉徴収された額が決算と変わった
    withholding_difference_amount: int


class TrialSnapshot(SnapshotInfo):
    # 計算の結果を登録したものとみなした仕訳と、残っている作業
    trial_notes: list[str]


class CloseResult(Output):
    snapshot: SnapshotInfo


class ReopenResult(Output):
    year: int
    message: str


# 設定と合わない仕訳の一覧
_MISMATCHED = "/books/journal-entries?mismatched=1"


class SettingsCheck(Output):
    """年分の設定が、税制の条件や、登録済みのものと合うか。"""

    year: int
    # 合わないものと、判定できないもの。無ければ空
    items: list[CheckItem]
    # 直す仕訳の数
    mismatched_entry_count: int


def check_settings(ctx: Context, year: int) -> SettingsCheck:
    """締めの前の検査のうち、設定を直したときに見るもの。"""
    fiscal_year = get_year(ctx, year)
    found = Checks()
    _settings(ctx, fiscal_year, found)
    _unusable(ctx, fiscal_year, found)
    link = f"/books/years/{year}?tab=adjustments"
    _consumption_tax_entries(ctx, fiscal_year, found, link)
    _liability(ctx, fiscal_year, found)
    return SettingsCheck(
        year=year,
        items=[x for x in found.items if x.status != "OK"],
        mismatched_entry_count=len(mismatched_entries(ctx, year)),
    )


def mismatched_entries(ctx: Context, year: int) -> set[str]:
    """申告の種類で使えない科目か、経理方式と違う分け方の、直す仕訳。"""
    fiscal_year = get_year(ctx, year)
    accounts = balances.load_accounts(ctx)
    unusable = [
        code
        for code, x in accounts.items()
        if contract.destination(x.report_line, fiscal_year.settings.return_type) is None
    ]
    x, undone = schema.posted_line, schema.journal_entry.alias()
    found = ctx.connection.execute(
        select(x.c.entry_id)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            x.c.kind.in_(("NORMAL", "ADJUSTMENT")),
            x.c.account_code.in_(unusable),
            undone.c.id.is_(None),
        )
    ).scalars()
    return {*found, *consumption_tax.unmatched_entries(ctx, fiscal_year)}


# 締めの前の検査


def check(ctx: Context, year: int, missing_files: Callable[[], int] | None = None) -> ClosingCheck:
    """missing_files は、ファイルの無い証憑を数える処理。保管場所が止まっていれば例外にする。"""
    fiscal_year = get_year(ctx, year)
    found = Checks()
    for run in (
        _transactions,
        _statements,
        _adjustments,
        _consumption_tax,
        _assets,
        _allowance,
        _balance,
        _details,
        _unusable,
        _report_lines,
        _settings,
        _confirmations,
        _previous_year,
        _integrity,
        _notices,
    ):
        run(ctx, fiscal_year, found)
    if missing_files:
        _files(found, missing_files)
    items = sorted(found.items, key=lambda x: ("BLOCKER", "NOTICE", "OK").index(x.status))
    return ClosingCheck(year=year, can_close=all(x.status != "BLOCKER" for x in items), items=items)


def _transactions(ctx: Context, year: FiscalYear, found: Checks) -> None:
    query = TransactionQuery(
        status="unposted", date_from=date(year.year, 1, 1), date_to=date(year.year, 12, 31)
    )
    count = transactions.search(ctx, query, None, 1).total
    found.add(
        "unposted_transactions",
        "未仕訳の取引",
        count,
        f"{count} 件",
        "/books/transactions",
        passed="0 件",
    )


def _year_ends(ctx: Context, year: int) -> list[statement_periods.YearEnd]:
    signs = {k: v.sign for k, v in balances.load_accounts(ctx).items()}
    return statement_periods.year_ends(ctx, year, signs)


def statement_gaps(ctx: Context, year: int) -> StatementGapList:
    get_year(ctx, year)
    return StatementGapList(items=[p for x in _year_ends(ctx, year) for p in x.gaps])


def _statements(ctx: Context, year: FiscalYear, found: Checks) -> None:
    opening = balances.openings(ctx)[year.year]
    ends = _year_ends(ctx, year.year)
    gaps = [f"{p.source_name} {p.start} から {p.end}（{p.message}）" for x in ends for p in x.gaps]
    found.add(
        "missing_statement_periods",
        "明細の無い期間",
        len(gaps),
        "、".join(gaps),
        "/books/imports",
        passed="ありません",
    )
    unknown = [x.name for x in ends if x.statement_amount is None and not x.gaps]
    found.add(
        "balance_not_confirmed",
        "残高の確認",
        len(unknown),
        f"{'、'.join(unknown)} の、年末の残高を確かめてください",
        "/books/masters?tab=sources",
        passed="済み",
    )
    different = []
    for x in ends:
        if x.statement_amount is None:
            continue
        ledger = balances.at(ctx, x.day, opening).get(x.account_code, 0)
        if ledger != x.statement_amount:
            different.append(f"{x.name} の差 {abs(ledger - x.statement_amount):,} 円")
    found.add(
        "statement_balance_mismatch",
        "明細の残高と帳簿の残高",
        len(different),
        "、".join(different),
        f"/books/reports?tab=ledger&from={year.year}-01-01&to={year.year}-12-31",
        passed="一致",
    )


def _adjustments(ctx: Context, year: FiscalYear, found: Checks) -> None:
    link = f"/books/years/{year.year}?tab=adjustments"
    for kind, name, plan in (
        ("depreciation", "減価償却の仕訳", depreciation.plan(ctx, year.year)),
        ("apportionment", "家事按分の仕訳", apportionment.plan(ctx, year.year)),
    ):
        reasons = [p.message for p in plan.problems]
        found.add(
            f"{kind}_not_calculable",
            f"{name}の計算",
            len(reasons),
            "、".join(reasons),
            link,
            passed="計算できます",
        )
        found.add(
            f"{kind}_not_registered",
            name,
            int(plan.status == "MISSING"),
            "登録していません",
            link,
            passed="対象なし" if plan.status == "NONE" else "登録済み",
        )
        found.add(
            f"{kind}_outdated",
            f"{name}の作り直し",
            int(plan.status == "STALE"),
            "計算が変わったので、作り直してください",
            link,
            passed="要りません",
        )


def _consumption_tax(ctx: Context, year: FiscalYear, found: Checks) -> None:
    link = f"/books/years/{year.year}?tab=adjustments"
    outcome = consumption_tax.calculate(ctx, year)
    if outcome is None:
        found.add("consumption_tax_not_registered", "消費税", 0, "", link, passed="免税の年分です")
        _consumption_tax_entries(ctx, year, found, link)
        return
    errors = outcome.errors
    found.add(
        "consumption_tax_not_calculable",
        "消費税の計算",
        # 未回答は、利用者への確認の項目で示す
        0 if outcome.is_unanswered else len(errors),
        "、".join(errors),
        # 足りないのは、質問への答えか、設定の値
        f"/books/years/{year.year}?tab=settings",
        passed="計算できます"
        if outcome.result
        else "確認に答えてから計算します"
        if outcome.is_unanswered
        else "止めています",
    )
    found.add(
        "consumption_tax_stopped",
        "消費税の計算を止める条件",
        len(outcome.stopped),
        "。".join(outcome.stopped) + "。このツールの外で計算し、申告してください",
        link,
        passed="ありません",
        is_notice=True,
    )
    plan = consumption_tax.plan(ctx, year.year)
    found.add(
        "consumption_tax_not_registered",
        "消費税の精算の仕訳",
        # 計算できないうちは、上の項目だけを示す
        int(plan.status == "MISSING" and not errors),
        "登録していません"
        if outcome.result
        else "計算を止めているので、決算仕訳として登録してください。税込経理では、"
        "納付額を翌年に計上する設定にもできます",
        link,
        passed="計算できるようになってから登録します"
        if errors
        else "対象なし"
        if plan.status == "NONE"
        else "登録済み",
    )
    _consumption_tax_entries(ctx, year, found, link)
    s = year.settings
    due = (s.interim_national_amount or 0) + (s.interim_local_amount or 0)
    paid = consumption_tax.interim_paid(ctx, year)
    found.add(
        "interim_tax_mismatch",
        "消費税の中間納付",
        int(due != paid),
        f"設定の額は {due:,} 円、帳簿の額は {paid:,} 円です",
        f"/books/years/{year.year}?tab=settings",
        passed="一致",
        is_notice=True,
    )


def _consumption_tax_entries(ctx: Context, year: FiscalYear, found: Checks, link: str) -> None:
    """設定を変えた後に残った仕訳。免税に変えた年分でも確かめる。"""
    plan = consumption_tax.plan(ctx, year.year)
    found.add(
        "consumption_tax_outdated",
        "消費税の精算の仕訳の作り直し",
        int(plan.status == "STALE"),
        "計算か設定が変わったので、作り直してください",
        link,
        passed="要りません",
    )
    count = len(consumption_tax.unmatched_entries(ctx, year))
    found.add(
        "tax_lines_mismatch",
        "経理方式と仕訳の消費税の行",
        count,
        f"{count} 件の仕訳が、年分の設定の経理方式と合いません。訂正して登録し直してください",
        _MISMATCHED,
        passed="合っています",
    )
    # 登録や作り直しで 0 になるものは、上の項目で示す
    rest = (
        [] if plan.status in ("MISSING", "STALE") else consumption_tax.remaining_balances(ctx, year)
    )
    found.add(
        "consumption_tax_accounts_remain",
        "仮受消費税などの残高",
        len(rest),
        "、".join(rest) + "を、0 円にしてください",
        "/books/reports",
        passed="0 円" if year.settings.tax_accounting == "EXCLUDED" else "対象なし",
    )


def _assets(ctx: Context, year: FiscalYear, found: Checks) -> None:
    link = "/books/assets"
    report = depreciation.report(ctx, year.year)
    over = report.special_used_amount - report.special_limit_amount
    found.add(
        "special_limit_exceeded",
        "少額減価償却資産の特例の限度額",
        int(over > 0),
        f"{over:,} 円超えています。通常の償却などにする資産を選んでください",
        link,
        passed="範囲内",
    )
    end = date(year.year, 12, 31)
    accounts = balances.load_accounts(ctx)
    current = balances.at(ctx, end, balances.openings(ctx)[year.year])
    ledger = sum(
        amount for code, amount in current.items() if accounts[code].report_line == "DEPRECIATION"
    )
    register = sum(
        h.expense_amount
        for a in assets.list_assets(ctx).items
        for h in a.history
        if h.year == year.year
    )
    different = [
        f"{x.account_name} の差 {abs(x.register_amount - x.ledger_amount):,} 円"
        for x in report.accounts
        if x.register_amount != x.ledger_amount
    ]
    if ledger != register:
        different.append(f"減価償却費の差 {abs(ledger - register):,} 円")
    found.add(
        "asset_register_mismatch",
        "固定資産台帳と帳簿の残高",
        len(different),
        "、".join(different),
        link,
        passed="一致",
    )


def _allowance(ctx: Context, year: FiscalYear, found: Checks) -> None:
    accounts = balances.load_accounts(ctx)
    opening = balances.openings(ctx)[year.year]
    current = balances.at(ctx, date(year.year, 12, 31), opening)

    def of(amounts: balances.Balances, line: str) -> int:
        return sum(
            amount * accounts[code].sign
            for code, amount in amounts.items()
            if accounts[code].report_line == line
        )

    link = f"/books/years/{year.year}?tab=adjustments"
    rest = of(opening, "BAD_DEBT_ALLOWANCE") - of(current, "BAD_DEBT_ALLOWANCE_REVERSAL")
    found.add(
        "allowance_not_reversed",
        "前年の貸倒引当金の戻し入れ",
        int(rest != 0),
        f"残り {rest:,} 円を戻し入れてください"
        if rest > 0
        else f"前年に繰り入れた額より {-rest:,} 円多く戻し入れています",
        link,
        passed="済み" if of(opening, "BAD_DEBT_ALLOWANCE") else "対象なし",
    )
    data = next(
        (
            x.detail
            for x in details.load(ctx, year.year)
            if isinstance(x.detail, details.AllowanceInput)
        ),
        None,
    )
    over = of(current, "BAD_DEBT_ALLOWANCE_COLLECTIVE") - details.allowance_limit(
        ctx, year.year, data
    )
    found.add(
        "allowance_limit_exceeded",
        "貸倒引当金の限度額",
        int(over > 0),
        f"一括評価の限度額を {over:,} 円超えています",
        f"/books/years/{year.year}?tab=details",
        passed="範囲内",
    )


def _balance(ctx: Context, year: FiscalYear, found: Checks) -> None:
    sheet = reports.balance_sheet(ctx, date(year.year, 12, 31))
    found.add(
        "unbalanced",
        "貸借",
        int(not sheet.is_balanced),
        f"差額 {abs(sheet.debit_total - sheet.credit_total):,} 円",
        "/books/reports",
        passed="一致",
    )


def _details(ctx: Context, year: FiscalYear, found: Checks) -> None:
    wrong = [x for x in details.checks(ctx, year.year) if not x.is_valid]
    found.add(
        "details_mismatch",
        "決算書の内訳",
        len(wrong),
        "、".join(f"{x.name}：{x.message}" for x in wrong),
        f"/books/years/{year.year}?tab=details",
        passed="科目の残高と一致",
    )


def unusable_lines(ctx: Context, year: FiscalYear) -> list[str]:
    """申告の書類で使えず、行き先も無いのに、残高のある科目。"""
    accounts = balances.load_accounts(ctx)
    current = balances.at(ctx, date(year.year, 12, 31), balances.openings(ctx)[year.year])
    return [
        accounts[code].name
        for code, amount in current.items()
        if amount
        and contract.destination(accounts[code].report_line, year.settings.return_type) is None
    ]


def _unusable(ctx: Context, year: FiscalYear, found: Checks) -> None:
    unusable = unusable_lines(ctx, year)
    found.add(
        "unusable_report_line",
        "申告の種類で使えない科目",
        len(unusable),
        "、".join(unusable),
        _MISMATCHED,
        passed="ありません",
    )


def _report_lines(ctx: Context, year: FiscalYear, found: Checks) -> None:
    accounts = balances.load_accounts(ctx)
    opening = balances.openings(ctx)[year.year]
    current = balances.at(ctx, date(year.year, 12, 31), opening)
    counts: dict[str, int] = {}
    long_names = []
    for code, info in accounts.items():
        if not (current.get(code) or opening.get(code)):
            continue
        line = contract.destination(info.report_line, year.settings.return_type)
        if line and contract.REPORT_LINES[line].is_extra:
            counts[line] = counts.get(line, 0) + 1
            if len(info.name) > contract.EXTRA_NAME_LENGTH:
                long_names.append(info.name)
    over = [
        f"{contract.REPORT_LINES[line].name} {count} 科目（{limit} 科目まで）"
        for line, count in counts.items()
        if (limit := contract.EXTRA_LIMITS.get((year.settings.return_type, line))) and count > limit
    ]
    found.add(
        "too_many_extra_accounts",
        "決算書に追加できる科目の数",
        len(over),
        f"{'、'.join(over)}。科目の決算書の行を、雑費などにまとめてください",
        "/books/masters",
        passed="範囲内",
    )
    found.add(
        "extra_account_name_too_long",
        "決算書に追加する科目の名前",
        len(long_names),
        f"{'、'.join(long_names)}。e-Tax に入る {contract.EXTRA_NAME_LENGTH} 文字までに、"
        "名前を短くしてください",
        "/books/masters",
        passed="入る長さです",
    )


def _settings(ctx: Context, year: FiscalYear, found: Checks) -> None:
    """設定を変えた後に、合わなくなった登録。"""
    wrong = []
    if year.settings.return_type == "WHITE":
        wrong += [
            f"{a.name}（少額減価償却資産の特例は、青色申告だけ）"
            for a in assets.list_assets(ctx).items
            if a.treatment == "SMALL_ASSET_SPECIAL" and a.service_started_on.year == year.year
        ]
    found.add(
        "settings_conflict",
        "設定と合わない登録",
        len(wrong),
        "、".join(wrong),
        "/books/assets",
        passed="ありません",
    )
    s = year.settings
    is_registered = s.invoice_registration_no is not None and (
        s.invoice_registered_on is None or s.invoice_registered_on <= date(year.year, 12, 31)
    )
    found.add(
        "registered_as_exempt",
        "登録番号と免税の設定",
        int(is_registered and s.consumption_tax_method == "EXEMPT"),
        "登録番号があるのに、免税の設定です。登録を受けている間は課税事業者になります。"
        "消費税の設定を直してください。登録が取り消されたか失効しているときは、登録番号を空にしてください",
        f"/books/years/{year.year}?tab=settings",
        passed="問題なし",
    )


def _confirmations(ctx: Context, year: FiscalYear, found: Checks) -> None:
    items = confirmations.list_confirmations(ctx, year.year).items
    link = f"/books/years/{year.year}?tab=settings"
    missing = [x for x in items if x.is_required and x.answer is None]
    found.add(
        "unanswered_confirmations",
        "利用者への確認",
        len(missing),
        "未回答：" + "、".join(x.question for x in missing),
        link,
        passed="すべて回答済み",
    )
    refused = [x for x in items if x.code in confirmations.MUST_BE_YES and x.answer == "NO"]
    found.add(
        "confirmation_conflict",
        "確認の答えと設定",
        len(refused),
        "「いいえ」と答えた確認があります。設定を直してください："
        + "、".join(x.question for x in refused),
        link,
        passed="合っています",
    )
    other = next((x.answer for x in items if x.code == "OTHER_TAXABLE_SALES"), None)
    # 課税事業者の年分の未回答は、利用者への確認の項目で示す
    is_shown = other is None and year.settings.consumption_tax_method != "EXEMPT"
    found.add(
        "other_taxable_sales",
        "帳簿に無い課税売上げ",
        int(other != "NONE" and not is_shown),
        "未回答です。来年と再来年に、消費税がかかるかを判定するために使います"
        if other is None
        else "あります。消費税の計算は、このツールではできません",
        link,
        passed="未回答" if is_shown else "ありません",
        is_notice=True,
    )


def _previous_year(ctx: Context, year: FiscalYear, found: Checks) -> None:
    opened = [y.year for y in list_years(ctx).items if y.year < year.year and y.state == "OPEN"]
    found.add(
        "previous_year_open",
        "前の年分の締め",
        len(opened),
        "、".join(f"{y} 年分" for y in opened) + "を先に締めてください",
        f"/books/years/{opened[0]}?tab=close" if opened else None,
        passed="済み" if not year.is_first else "対象なし",
    )


def _integrity(ctx: Context, year: FiscalYear, found: Checks) -> None:
    problems = integrity.check(ctx)
    found.add(
        "integrity_problems",
        "データの検査",
        sum(problems.values()),
        "、".join(f"{k} {v} 件" for k, v in problems.items()),
        "/books",
        passed="誤りなし",
    )


def _notices(ctx: Context, year: FiscalYear, found: Checks) -> None:
    c = ctx.connection
    first, last = f"{year.year}-01-01", f"{year.year}-12-31"
    lines = sources.search_lines(
        ctx,
        SourceLineQuery(
            nature="DETAIL",
            link="unlinked",
            date_from=date(year.year, 1, 1),
            date_to=date(year.year, 12, 31),
        ),
        None,
        1,
    ).total
    found.add(
        "unlinked_details",
        "未結付の利用明細",
        lines,
        f"{lines} 件",
        "/books/transactions?tab=lines",
        passed="0 件",
        is_notice=True,
    )
    x, a, k, d = (
        schema.posted_line,
        schema.account,
        schema.document_link,
        schema.document,
    )
    r = schema.journal_entry.alias()
    count = c.execute(
        select(func.count(x.c.entry_id.distinct()))
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            a.c.category == "EXPENSE",
            x.c.kind == "NORMAL",
            x.c.entry_date.between(first, last),
            r.c.id.is_(None),
            ~exists().where(
                k.c.journal_entry_id == x.c.entry_id,
                k.c.unlinked_at.is_(None),
                d.c.id == k.c.document_id,
                d.c.voided_at.is_(None),
            ),
        )
    ).scalar_one()
    found.add(
        "expenses_without_document",
        "証憑の無い経費",
        count,
        f"{count} 件",
        "/books/journal-entries?undocumented=1",
        passed="0 件",
        is_notice=True,
    )
    candidates = asset_candidates.list_candidates(ctx, year.year).items
    found.add(
        "possible_fixed_assets",
        "固定資産かもしれない経費",
        len(candidates),
        f"{len(candidates)} 件。"
        + "、".join(f"{x.entry_date} {x.description} {x.amount:,} 円" for x in candidates[:5])
        + ("など" if len(candidates) > 5 else ""),
        "/books/assets",
        passed="ありません",
        is_notice=True,
    )
    clearing = c.execute(
        select(a.c.code).where(a.c.system_role == "TRANSFER_CLEARING")
    ).scalar_one()
    current = balances.at(ctx, date(year.year, 12, 31), balances.openings(ctx)[year.year])
    rest = current.get(clearing, 0)
    found.add(
        "transfer_clearing",
        "資金移動中の残高",
        int(rest != 0),
        f"{abs(rest):,} 円。年をまたぐ口座間の移動でなければ、仕訳を確かめてください",
        f"/books/reports?tab=ledger&account={clearing}",
        passed="0 円",
        is_notice=True,
    )
    _liability(ctx, year, found)
    is_early = year.closed_business_on is None and today_jst() < date(year.year, 12, 31)
    found.add(
        "year_not_ended",
        "年の終わり",
        int(is_early),
        "年末より前です。締めた後の取引を仕訳するには、締めの解除が要ります",
        passed="済み",
        is_notice=True,
    )


def _liability(ctx: Context, year: FiscalYear, found: Checks) -> None:
    """設定と、過去の課税売上高からの判定が合うか。"""
    judged = consumption_tax.judge(ctx, year)
    is_unknown = year.settings.consumption_tax_method == "EXEMPT" and judged.is_taxable is None
    found.add(
        "tax_liability_suspected",
        "消費税の設定と過去の課税売上高",
        len(judged.findings) + is_unknown,
        "過去の課税売上高が分からないので、免税でよいかを判定していません"
        if is_unknown
        else "。".join(judged.findings) + "。設定を確かめてください",
        f"/books/years/{year.year}?tab=settings",
        passed="問題なし",
        is_notice=True,
    )


def _files(found: Checks, missing_files: Callable[[], int]) -> None:
    try:
        count = missing_files()
        message = f"{count} 件の証憑のファイルが、保管場所にありません"
    except Problem:
        count, message = 1, "証憑の保管場所に接続できず、ファイルの有無を確かめられません"
    found.add(
        "missing_document_files",
        "証憑のファイル",
        count,
        message,
        "/books/documents",
        passed="そろっています",
        is_notice=True,
    )


# 決算スナップショット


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
        ("消費税", consumption_tax.plan, consumption_tax.apply),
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
