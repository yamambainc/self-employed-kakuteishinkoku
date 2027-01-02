"""仕訳の登録、訂正、取り消し、検索。"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, cast

from arithmetic import Rounding, tax_included
from closing_contract import REPORT_LINES
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found, unprocessable

from books.domain.consumption_tax import Period, RateKind, split_line
from books.store import accounts as stored_accounts
from books.store import journal as store
from books.store import partners as stored_partners
from books.store.tax import DatabaseRules
from books.types.accounts import Account, ReadOnlyRole, TaxCategory
from books.types.journal import (
    AdjustmentType,
    DocumentCandidateQuery,
    DocumentCandidates,
    DocumentMatch,
    DocumentMatchQuery,
    EntryContent,
    EntryInput,
    EntryPage,
    EntryQuery,
    EntryRef,
    InvoiceStatus,
    JournalEntry,
    LineInput,
    Side,
)
from books.types.years import FiscalYear
from books.usecase import liabilities
from books.usecase.context import Context
from books.usecase.tax_periods import covers, taxable_periods
from books.usecase.tax_rates import consumption_rate
from books.usecase.years import get_year, list_years, year_closed

OPPOSITE: Mapping[str, Side] = {"DEBIT": "CREDIT", "CREDIT": "DEBIT"}
# 白色の年に使えず、行き先も無い行
BLUE_ONLY = {k for k, x in REPORT_LINES.items() if x.is_blue_only and not x.white_destination}
# 直す場所の案内と、API のパス
_MANAGERS = {
    "OPENING": (
        "開始仕訳は、期首残高の入力で直してください",
        "/fiscal-years/{}/opening-balances",
    ),
    "INVOICE": ("請求から作った仕訳です。売掛金の画面で直してください", "/invoices/{}"),
    "SETTLEMENT": (
        "消込から作った仕訳です。売掛金の画面で、消込を取り消してください",
        "/settlements/{}/void",
    ),
    "ASSET": (
        "固定資産の登録で作った仕訳です。固定資産の画面で直してください",
        "/fixed-assets/{}",
    ),
    "DISPOSAL": (
        "除却や売却で作った仕訳です。固定資産の画面で、除却や売却を取り消してください",
        "/fixed-assets/{}/disposal/void",
    ),
    "DEPRECIATION": (
        "減価償却から作った仕訳です。固定資産を直すと、作り直せます",
        "/fiscal-years/{}/adjustments/depreciation",
    ),
    "APPORTIONMENT": (
        "家事按分から作った仕訳です。按分の割合を直すと、作り直せます",
        "/fiscal-years/{}/adjustments/apportionment",
    ),
}
RETURNED = {
    "purchase_taxable_": "purchase_return_taxable_",
    "sale_taxable_": "sale_return_taxable_",
}


# 登録


@dataclass(frozen=True)
class Facts:
    """仕訳の検査と補完に使うデータ。たくさんの仕訳を登録するときは、1 回だけ読んで使い回す。

    どれも、仕訳を登録しても変わらない。
    """

    years: Mapping[int, FiscalYear]
    accounts: Mapping[str, Account]
    tax_categories: Mapping[str, TaxCategory]
    taxable_periods: Sequence[Period]

    def account_of(self, role: ReadOnlyRole) -> str:
        """自動で作る仕訳の行に使う科目。"""
        return next(x.code for x in self.accounts.values() if x.system_role == role)


def read_facts(ctx: Context) -> Facts:
    return Facts(
        years={y.year: y for y in list_years(ctx).items},
        accounts={x.code: x for x in stored_accounts.registered(ctx.connection)},
        tax_categories={x.code: x for x in stored_accounts.tax_categories(ctx.connection)},
        taxable_periods=taxable_periods(ctx),
    )


def create_entry(ctx: Context, data: EntryInput) -> JournalEntry:
    entry_id = post(
        ctx,
        data,
        kind=data.kind,
        adjustment_type=data.adjustment_type,
        target_year=data.target_year,
    )
    return get_entry(ctx, entry_id)


def post(
    ctx: Context,
    data: EntryContent,
    *,
    kind: Literal["OPENING", "NORMAL", "ADJUSTMENT"],
    corrects: str | None = None,
    reason: str | None = None,
    adjustment_type: AdjustmentType | None = None,
    target_year: int | None = None,
    facts: Facts | None = None,
) -> str:
    """検査して仕訳を確定し、ID を返す。"""
    lines = _complete(ctx, facts or read_facts(ctx), data, with_tax=kind != "OPENING")
    liabilities.check(ctx, data)
    entry_id = new_id()
    store.insert(
        ctx.connection,
        entry_id,
        [(new_id(), line) for line in lines],
        entry_date=data.entry_date,
        kind=kind,
        description=data.description.strip(),
        actor=ctx.actor,
        posted_at=now_utc(),
        corrects_entry_id=corrects,
        reason=reason,
        adjustment_type=adjustment_type,
        target_year=(target_year or data.entry_date.year) if adjustment_type else None,
    )
    link_documents(ctx, entry_id, data.document_ids)
    return entry_id


def open_year(ctx: Context, day: date) -> FiscalYear:
    """day の年分。作成していないか、締めてあればエラーにする。"""
    return _open_year({y.year: y for y in list_years(ctx).items}, day)


def _open_year(years: Mapping[int, FiscalYear], day: date) -> FiscalYear:
    year = years.get(day.year)
    if year is None:
        raise unprocessable(
            "year_not_found",
            f"{day.year} 年分を作成していません",
            [("/entry_date", "年分を作成した年の日にしてください")],
        )
    if year.state == "CLOSED":
        raise year_closed(day.year)
    if day < year.book_start_date:
        raise unprocessable(
            "before_book_start",
            "帳簿の開始日より前の日です",
            [("/entry_date", f"{year.book_start_date} 以後の日にしてください")],
        )
    return year


def _complete(
    ctx: Context, facts: Facts, data: EntryContent, *, with_tax: bool
) -> list[dict[str, Any]]:
    """科目、取引先、税区分を検査し、省かれた項目を補う。"""
    year = _open_year(facts.years, data.entry_date)
    accounts, categories = facts.accounts, facts.tax_categories
    partners = stored_partners.known_ids(
        ctx.connection, {x.partner_id for x in data.lines if x.partner_id}
    )

    unknown: list[tuple[str, str]] = []
    by_setting: list[tuple[str, str]] = []
    for i, line in enumerate(data.lines):
        account = accounts.get(line.account_code)
        if account and account.system_role == "OWNER_DRAW_WITHHOLDING" and not line.partner_id:
            # 支払者ごとに、収入と税額を集計するため
            unknown.append((f"/lines/{i}/partner_id", "源泉徴収した取引先を選んでください"))
        if account is None or not account.is_active:
            unknown.append((f"/lines/{i}/account_code", "使えない科目です"))
        elif year.settings.return_type == "WHITE" and account.report_line in BLUE_ONLY:
            by_setting.append((f"/lines/{i}/account_code", "白色申告の年には使えない科目です"))
        if line.partner_id and line.partner_id not in partners:
            unknown.append((f"/lines/{i}/partner_id", "登録していない取引先です"))
        if line.tax_category_code and line.tax_category_code not in categories:
            unknown.append((f"/lines/{i}/tax_category_code", "登録していない税区分です"))
    if unknown:
        raise unprocessable("unknown_account", "科目、取引先、税区分を確かめてください", unknown)
    if by_setting:
        raise unprocessable("not_allowed_by_setting", "この年分の設定では使えません", by_setting)
    check_balance(data.lines)

    completed: list[dict[str, Any]] = []
    undecided: list[tuple[str, str]] = []
    splitter = _TaxSplitter(facts, ctx.rules, data.entry_date) if with_tax else None
    for i, line in enumerate(data.lines):
        account = accounts[line.account_code]
        code = line.tax_category_code
        if with_tax and code is None:
            code = _default_tax_category(account, line.side)
            if code is None and account.category in ("REVENUE", "EXPENSE"):
                undecided.append((f"/lines/{i}/tax_category_code", "税区分を選んでください"))
        values = {
            "side": line.side,
            "account_code": line.account_code,
            "amount": line.amount,
            "partner_id": line.partner_id,
            "settles_line_id": line.settles_line_id,
            "memo": line.memo,
            **_tax(ctx, i, line, categories[code] if code else None, data.entry_date),
        }
        child = splitter.split(values, line, categories[code]) if splitter and code else None
        completed.append(values)
        if child:
            completed.append({**child, "tax_parent_line_no": len(completed)})
    if undecided:
        raise unprocessable(
            "tax_category_required",
            "この科目は、内容によって税区分が変わります。税区分を選んでください",
            undecided,
        )
    return completed


class _TaxSplitter:
    """税抜経理の年分で、税込の行を、本体と消費税の行に分ける。"""

    def __init__(self, facts: Facts, rules: DatabaseRules, entry_date: date) -> None:
        self._facts = facts
        self._rules = rules
        self._entry_date = entry_date
        settings = facts.years[entry_date.year].settings
        starts = settings.taxable_from
        self._is_on = (
            settings.tax_accounting == "EXCLUDED" and starts is not None and entry_date >= starts
        )

    def split(
        self, values: dict[str, Any], line: LineInput, category: TaxCategory
    ) -> dict[str, Any] | None:
        """values を本体の額に変え、消費税の行を返す。分けない行では None を返す。"""
        if not self._is_on or category.treatment != "TAXABLE":
            return None
        tax_date = line.tax_date or self._entry_date
        # 免税だった時の取引の返品や貸倒れでは、消費税を動かさない
        if not covers(self._facts.taxable_periods, tax_date):
            return None
        is_purchase = category.side in ("PURCHASE", "PURCHASE_RETURN")
        parts = split_line(
            line.amount,
            cast(RateKind, category.rate_kind),
            tax_date,
            self._rules,
            invoice_status=values["invoice_status"] if is_purchase else None,
            stated_tax=line.tax_amount,
        )
        if parts.tax == 0 or parts.net == 0:
            return None
        values["amount"] = parts.net
        role: ReadOnlyRole = "INPUT_TAX" if is_purchase else "OUTPUT_TAX"
        return {
            "side": line.side,
            "account_code": self._facts.account_of(role),
            "amount": parts.tax,
            "partner_id": line.partner_id,
        }


def output_tax(ctx: Context, amount: int, category_code: str, day: date) -> int:
    """売上の税込の額のうち、税抜経理で仮受消費税に分ける額。分けない年分では 0。"""
    get_year(ctx, day.year)
    facts = read_facts(ctx)
    category = facts.tax_categories[category_code]
    line = LineInput(side="CREDIT", account_code="", amount=amount) if amount else None
    child = _TaxSplitter(facts, ctx.rules, day).split({}, line, category) if line else None
    return int(child["amount"]) if child else 0


def check_balance(lines: Sequence[LineInput]) -> None:
    debit = sum(x.amount for x in lines if x.side == "DEBIT")
    credit = sum(x.amount for x in lines if x.side == "CREDIT")
    if debit != credit or len(lines) < 2:
        raise unprocessable(
            "unbalanced_entry",
            "借方と貸方の合計が一致しません",
            [("/lines", f"差額 {abs(debit - credit):,} 円")],
        )


def returned_category(code: str | None) -> str | None:
    """課税仕入や課税売上の税区分に対応する、返品と値引きの税区分。ほかはそのまま返す。"""
    for taxable, returned in RETURNED.items():
        if code and code.startswith(taxable):
            return returned + code.removeprefix(taxable)
    return code


def _default_tax_category(account: Account, side: Side) -> str | None:
    """科目の既定の税区分。費用の貸方と収益の借方は、返品や値引きとみなす。"""
    code: str | None = account.default_tax_category
    if account.category == "ASSET" and side == "CREDIT":
        # 償却、除却、売却で資産を減らす行は、仕入ではない
        return None
    if code and (account.category, side) in (("EXPENSE", "CREDIT"), ("REVENUE", "DEBIT")):
        return returned_category(code)
    return code


def _tax(
    ctx: Context, index: int, line: LineInput, category: TaxCategory | None, entry_date: date
) -> dict[str, Any]:
    where = f"/lines/{index}"
    given = [
        name
        for name in ("tax_date", "tax_amount", "invoice_status", "simplified_category")
        if getattr(line, name) is not None
    ]
    if category is None:
        if given:
            raise unprocessable(
                "tax_not_applicable",
                "税区分の無い行に、消費税の項目があります",
                [(f"{where}/{n}", "税区分を指定してください") for n in given],
            )
        return {}
    tax_date = line.tax_date or entry_date
    if category.side in ("SALE", "PURCHASE") and tax_date.year != entry_date.year:
        raise unprocessable(
            "tax_date_year_mismatch",
            "税率を決める日が、取引日と違う年です",
            [(f"{where}/tax_date", "取引日と同じ年の日にしてください")],
        )
    values: dict[str, Any] = {
        "tax_category_code": category.code,
        "tax_date": tax_date.isoformat(),
    }
    is_purchase = category.side in ("PURCHASE", "PURCHASE_RETURN")
    if category.treatment != "TAXABLE":
        extra = [n for n in ("tax_amount", "invoice_status", "simplified_category") if n in given]
        if extra:
            raise unprocessable(
                "tax_not_applicable",
                "課税でない行に、消費税の項目があります",
                [(f"{where}/{n}", "課税の行だけに指定できます") for n in extra],
            )
        return values
    if line.invoice_status and not is_purchase:
        raise unprocessable(
            "tax_not_applicable",
            "仕入でない行に、控除の根拠があります",
            [(f"{where}/invoice_status", "課税仕入の行だけに指定できます")],
        )
    if line.simplified_category:
        if category.side not in ("SALE", "SALE_RETURN"):
            raise unprocessable(
                "tax_not_applicable",
                "売上でない行に、簡易課税の事業区分があります",
                [(f"{where}/simplified_category", "課税売上の行だけに指定できます")],
            )
        if line.simplified_category not in ctx.rules.simplified_categories(entry_date.year):
            raise unprocessable(
                "tax_not_applicable",
                "簡易課税の事業区分が正しくありません",
                [(f"{where}/simplified_category", "事業区分を選んでください")],
            )
        values["simplified_category"] = line.simplified_category
    # 課税の税区分には、必ず税率の種類がある
    assert category.rate_kind is not None
    rate = consumption_rate(ctx, tax_date, category.rate_kind)
    if line.tax_amount is not None and line.tax_amount > line.amount:
        raise unprocessable(
            "tax_amount_too_large",
            "消費税額が、行の金額より大きくなっています",
            [(f"{where}/tax_amount", "行の金額以下にしてください")],
        )
    values["tax_rule_set_id"] = rate.rule_set_id
    values["tax_amount"] = (
        line.tax_amount
        if line.tax_amount is not None
        else tax_included(line.amount, rate.ratio, Rounding.FLOOR)
    )
    if is_purchase:
        values["invoice_status"] = line.invoice_status or default_invoice_status(
            ctx, line.partner_id, tax_date
        )
    return values


def default_invoice_status(ctx: Context, partner_id: str | None, day: date) -> InvoiceStatus:
    if partner_id and stored_partners.is_invoice_issuer(ctx.connection, partner_id, day):
        return "QUALIFIED"
    return "TRANSITIONAL" if ctx.rules.has_transitional_credit(day) else "NONE"


# 訂正と取り消し


def reverse(ctx: Context, entry_id: str, reason: str) -> str:
    """反対仕訳を追加し、取引との対応を外す。"""
    entry = get_entry(ctx, entry_id)
    payments = store.active_payments(ctx.connection, [entry_id]).get(entry_id, [])
    years = {y.year: y for y in list_years(ctx).items}
    if problem := fixed_reason(entry, years) or payments_reason(payments):
        raise problem
    [reversal_id] = add_reversals(ctx, [entry], reason)
    return reversal_id


def fixed_reason(entry: JournalEntry, years: Mapping[int, FiscalYear]) -> Problem | None:
    """仕訳そのものの状態のために、打ち消せない理由。"""
    try:
        _open_year(years, entry.entry_date)
    except Problem as problem:
        return problem
    if entry.reversed_by:
        return conflict("already_reversed", "この仕訳は、すでに打ち消されています")
    return None


def payments_reason(payments: Sequence[EntryRef]) -> Problem | None:
    """残る支払いのために、計上を打ち消せない理由。"""
    if not payments:
        return None
    return conflict(
        "has_settlements",
        "この仕訳を決済した仕訳があります。先に取り消してください",
        entry_ids=[x.id for x in payments],
    )


def add_reversals(ctx: Context, entries: Sequence[JournalEntry], reason: str) -> list[str]:
    """打ち消せると確かめた仕訳に、反対仕訳を追加し、取引との対応を外す。"""
    c, now = ctx.connection, now_utc()
    entry_ids = [x.id for x in entries]
    lines = store.reversed_lines(c, entry_ids)
    reversal_ids = [new_id() for _ in entries]
    for reversal_id, entry in zip(reversal_ids, entries, strict=True):
        store.insert(
            c,
            reversal_id,
            [(new_id(), line) for line in lines[entry.id]],
            entry_date=entry.entry_date,
            kind="REVERSAL",
            description=entry.description,
            actor=ctx.actor,
            posted_at=now,
            reverses_entry_id=entry.id,
            reason=reason,
        )
    store.release_postings(c, entry_ids, now)
    return reversal_ids


def changeable(ctx: Context, entry_id: str) -> JournalEntry:
    """この API で訂正と取り消しができる仕訳。"""
    entry = get_entry(ctx, entry_id)
    if problem := managed_reason(entry):
        raise problem
    return entry


def managed_reason(entry: JournalEntry) -> Problem | None:
    """ほかの機能が作った仕訳か反対仕訳なので、この API で変えられない理由。"""
    if entry.managed_by and not entry.reversed_by:
        title, path = _MANAGERS[entry.managed_by.kind]
        return conflict("managed_entry", title, managed_by=path.format(entry.managed_by.id))
    if entry.kind == "REVERSAL":
        return conflict(
            "already_reversed", "反対仕訳は取り消せません。仕訳を新しく登録してください"
        )
    return None


# 証憑


def link_documents(ctx: Context, entry_id: str, document_ids: Iterable[str]) -> None:
    c = ctx.connection
    for document_id in dict.fromkeys(document_ids):
        if not store.is_linkable_document(c, document_id):
            raise unprocessable(
                "document_not_usable",
                "結び付けられない証憑があります",
                [("/document_ids", "登録済みで、無効にしていない証憑を選んでください")],
            )
        if not store.is_document_linked(c, entry_id, document_id):
            store.insert_document_link(
                c, new_id(), entry_id, document_id, linked_at=now_utc(), linked_by=ctx.actor
            )


# 参照


def get_entry(ctx: Context, entry_id: str) -> JournalEntry:
    found = load_entries(ctx, [entry_id])
    if not found:
        raise not_found("仕訳")
    return found[0]


def load_entries(ctx: Context, ids: Sequence[str]) -> list[JournalEntry]:
    """ids の順に、関係するデータと一緒に読む。"""
    return store.load(ctx.connection, ids)


def search_entries(ctx: Context, query: EntryQuery, cursor: str | None, limit: int) -> EntryPage:
    return store.search(ctx.connection, query, cursor, limit)


def document_candidates(
    ctx: Context, query: DocumentCandidateQuery, limit: int
) -> DocumentCandidates:
    """証憑を結び付ける仕訳の候補。合いそうなものから並ぶ。"""
    return store.document_candidates(ctx.connection, query, limit)


def match_document(ctx: Context, query: DocumentMatchQuery) -> DocumentMatch:
    """証憑の金額と一致する仕訳のうち、最も合うもの。金額は、先のものを優先する。"""
    unavailable: DocumentMatch | None = None
    for amount in query.amounts:
        found = store.match_document(ctx.connection, amount, query.day)
        if found.entry:
            return found
        if found.unavailable and not unavailable:
            unavailable = found
    return unavailable or DocumentMatch(
        entry=None, amount=None, matched_by=None, other_count=0, unavailable=None
    )
