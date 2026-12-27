"""仕訳の登録、訂正、取り消し、検索。"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Any, Literal, Self

from arithmetic import Rounding, tax_included
from closing_contract import REPORT_LINES
from pydantic import Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import ColumnElement, Row, and_, exists, func, or_, select

from books.domain.consumption_tax import split_line
from books.store import schema, tax
from books.usecase import liabilities
from books.usecase.context import Context
from books.usecase.tax_periods import covers, taxable_periods
from books.usecase.values import MAX_AMOUNT
from books.usecase.years import get_year, year_closed

Side = Literal["DEBIT", "CREDIT"]
InvoiceStatus = Literal["QUALIFIED", "LEDGER_ONLY", "TRANSITIONAL", "NONE"]
EntryKind = Literal["OPENING", "NORMAL", "ADJUSTMENT", "REVERSAL"]
AdjustmentType = Literal["DEPRECIATION", "APPORTIONMENT", "CONSUMPTION_TAX"]
ManagerKind = Literal[
    "OPENING",
    "INVOICE",
    "SETTLEMENT",
    "ASSET",
    "DISPOSAL",
    "DEPRECIATION",
    "APPORTIONMENT",
]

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


class LineInput(Input):
    side: Side
    account_code: str
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    partner_id: str | None = None
    # 省くと、科目の既定の税区分を使う
    tax_category_code: str | None = None
    tax_date: date | None = Field(default=None, strict=False)
    tax_amount: int | None = Field(default=None, ge=0)
    invoice_status: InvoiceStatus | None = None
    # 課税売上の行だけ。省くと、簡易課税の計算では年分の設定の事業区分を使う
    simplified_category: str | None = None
    # 負債の支払いの行で、計上したときの仕訳行を指す
    settles_line_id: str | None = None
    memo: str | None = Field(default=None, max_length=200)


class EntryContent(Input):
    """取引から作る仕訳の内容。"""

    entry_date: date = Field(strict=False)
    description: str = Field(default="", max_length=200)
    lines: list[LineInput] = Field(min_length=1, max_length=100)
    document_ids: list[str] = Field(default=[], max_length=50)


class EntryInput(EntryContent):
    kind: Literal["NORMAL", "ADJUSTMENT"] = "NORMAL"
    # 消費税の精算の仕訳を、利用者が登録するとき
    adjustment_type: Literal["CONSUMPTION_TAX"] | None = None
    target_year: int | None = Field(default=None, ge=2000, le=2100)

    @model_validator(mode="after")
    def _has_target(self) -> Self:
        if (self.adjustment_type is None) != (self.target_year is None):
            raise ValueError("精算の仕訳では、計算の対象の年分を指定してください")
        if self.adjustment_type and self.kind != "ADJUSTMENT":
            raise ValueError("精算の仕訳は、決算の仕訳として登録してください")
        return self


class CorrectionInput(Input):
    reason: str = Field(min_length=1, max_length=200)
    entry: EntryContent


class ReversalInput(Input):
    reason: str = Field(min_length=1, max_length=200)


class JournalLine(Output):
    id: str
    line_no: int
    side: Side
    account_code: str
    account_name: str
    amount: int
    partner_id: str | None
    partner_name: str | None
    tax_category_code: str | None
    tax_category_name: str | None
    tax_date: date | None
    tax_amount: int | None
    invoice_status: InvoiceStatus | None
    simplified_category: str | None
    # 税抜経理の消費税の行で、本体の行の番号
    tax_parent_line_no: int | None
    # 分けた消費税の行を足した、税込の額
    gross_amount: int
    settles_line_id: str | None
    memo: str | None


class EntryRef(Output):
    id: str
    entry_no: int


class EntryManager(Output):
    """仕訳を作った機能。直すときは、その機能で直す。"""

    kind: ManagerKind
    # 請求、消込、固定資産の ID。期首残高と決算の仕訳では年分
    id: str


class LinkedDocument(Output):
    id: str
    file_name: str
    media_type: str


class LinkedTransaction(Output):
    id: str
    source_name: str
    line_date: date
    signed_amount: int


class JournalEntry(Output):
    id: str
    year: int
    entry_no: int
    entry_date: date
    kind: EntryKind
    # 決算の仕訳の種類と、計算の対象の年分
    adjustment_type: AdjustmentType | None
    target_year: int | None
    description: str
    amount: int
    lines: list[JournalLine]
    reason: str | None
    actor: str
    posted_at: str
    # この仕訳が打ち消した仕訳と、この仕訳を打ち消した仕訳
    reverses: EntryRef | None
    reversed_by: EntryRef | None
    # この仕訳が訂正した仕訳と、この仕訳を訂正した仕訳
    corrects: EntryRef | None
    corrected_by: EntryRef | None
    documents: list[LinkedDocument]
    transactions: list[LinkedTransaction]
    managed_by: EntryManager | None
    is_changeable: bool


class EntryPage(paging.Page):
    items: list[JournalEntry]


class CorrectionResult(Output):
    reversal: JournalEntry
    entry: JournalEntry


# 登録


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
) -> str:
    """検査して仕訳を確定し、ID を返す。"""
    lines = _complete(ctx, data, with_tax=kind != "OPENING")
    liabilities.check(ctx, data)
    entry_id = _write(
        ctx,
        entry_date=data.entry_date,
        kind=kind,
        description=data.description.strip(),
        lines=lines,
        corrects_entry_id=corrects,
        reason=reason,
        adjustment_type=adjustment_type,
        target_year=(target_year or data.entry_date.year) if adjustment_type else None,
    )
    link_documents(ctx, entry_id, data.document_ids)
    return entry_id


def open_year(ctx: Context, day: date) -> Row[Any]:
    """day の年分。作成していないか、締めてあればエラーにする。"""
    y, s = schema.fiscal_year, schema.fiscal_year_setting
    row = ctx.connection.execute(
        select(y, s.c.return_type).join(s, s.c.year == y.c.year).where(y.c.year == day.year)
    ).one_or_none()
    if row is None:
        raise unprocessable(
            "year_not_found",
            f"{day.year} 年分を作成していません",
            [("/entry_date", "年分を作成した年の日にしてください")],
        )
    if row.state == "CLOSED":
        raise year_closed(day.year)
    if day.isoformat() < row.book_start_date:
        raise unprocessable(
            "before_book_start",
            "帳簿の開始日より前の日です",
            [("/entry_date", f"{row.book_start_date} 以後の日にしてください")],
        )
    return row


def _complete(ctx: Context, data: EntryContent, *, with_tax: bool) -> list[dict[str, Any]]:
    """科目、取引先、税区分を検査し、省かれた項目を補う。"""
    year = open_year(ctx, data.entry_date)
    accounts = _by_key(ctx, schema.account, "code", {x.account_code for x in data.lines})
    partners = _by_key(
        ctx, schema.partner, "id", {x.partner_id for x in data.lines if x.partner_id}
    )
    categories = _by_key(ctx, schema.tax_category, "code", None)

    unknown: list[tuple[str, str]] = []
    by_setting: list[tuple[str, str]] = []
    for i, line in enumerate(data.lines):
        account = accounts.get(line.account_code)
        if account and account.system_role == "OWNER_DRAW_WITHHOLDING" and not line.partner_id:
            # 支払者ごとに、収入と税額を集計するため
            unknown.append((f"/lines/{i}/partner_id", "源泉徴収した取引先を選んでください"))
        if account is None or not account.is_active:
            unknown.append((f"/lines/{i}/account_code", "使えない科目です"))
        elif year.return_type == "WHITE" and account.report_line in BLUE_ONLY:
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
    splitter = _TaxSplitter(ctx, data.entry_date) if with_tax else None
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

    def __init__(self, ctx: Context, entry_date: date) -> None:
        self._ctx = ctx
        self._entry_date = entry_date
        settings = get_year(ctx, entry_date.year).settings
        starts = settings.taxable_from
        self._is_on = (
            settings.tax_accounting == "EXCLUDED" and starts is not None and entry_date >= starts
        )
        self._periods = taxable_periods(ctx) if self._is_on else ()
        self._rules = tax.DatabaseRules(ctx.connection)

    def split(
        self, values: dict[str, Any], line: LineInput, category: Row[Any]
    ) -> dict[str, Any] | None:
        """values を本体の額に変え、消費税の行を返す。分けない行では None を返す。"""
        if not self._is_on or category.treatment != "TAXABLE":
            return None
        tax_date = line.tax_date or self._entry_date
        # 免税だった時の取引の返品や貸倒れでは、消費税を動かさない
        if not covers(self._periods, tax_date):
            return None
        is_purchase = category.side in ("PURCHASE", "PURCHASE_RETURN")
        parts = split_line(
            line.amount,
            category.rate_kind,
            tax_date,
            self._rules,
            invoice_status=values["invoice_status"] if is_purchase else None,
            stated_tax=line.tax_amount,
        )
        if parts.tax == 0 or parts.net == 0:
            return None
        values["amount"] = parts.net
        role = "INPUT_TAX" if is_purchase else "OUTPUT_TAX"
        a = schema.account
        account = self._ctx.connection.execute(
            select(a.c.code).where(a.c.system_role == role)
        ).scalar_one()
        return {
            "side": line.side,
            "account_code": account,
            "amount": parts.tax,
            "partner_id": line.partner_id,
        }


def output_tax(ctx: Context, amount: int, category_code: str, day: date) -> int:
    """売上の税込の額のうち、税抜経理で仮受消費税に分ける額。分けない年分では 0。"""
    t = schema.tax_category
    category = ctx.connection.execute(select(t).where(t.c.code == category_code)).one()
    line = LineInput(side="CREDIT", account_code="", amount=amount) if amount else None
    child = _TaxSplitter(ctx, day).split({}, line, category) if line else None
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


def _default_tax_category(account: Row[Any], side: Side) -> str | None:
    """科目の既定の税区分。費用の貸方と収益の借方は、返品や値引きとみなす。"""
    code: str | None = account.default_tax_category
    if account.category == "ASSET" and side == "CREDIT":
        # 償却、除却、売却で資産を減らす行は、仕入ではない
        return None
    if code and (account.category, side) in (("EXPENSE", "CREDIT"), ("REVENUE", "DEBIT")):
        return returned_category(code)
    return code


def _tax(
    ctx: Context, index: int, line: LineInput, category: Row[Any] | None, entry_date: date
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
        if line.simplified_category not in tax.simplified_categories(
            ctx.connection, entry_date.year
        ):
            raise unprocessable(
                "tax_not_applicable",
                "簡易課税の事業区分が正しくありません",
                [(f"{where}/simplified_category", "事業区分を選んでください")],
            )
        values["simplified_category"] = line.simplified_category
    rate = tax.consumption_rate(ctx.connection, tax_date, category.rate_kind)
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
    r = schema.partner_invoice_registration
    if (
        partner_id
        and ctx.connection.execute(
            select(r.c.id).where(
                r.c.partner_id == partner_id,
                r.c.valid_from <= day.isoformat(),
                r.c.valid_to >= day.isoformat(),
            )
        ).first()
    ):
        return "QUALIFIED"
    return "TRANSITIONAL" if tax.has_transitional_credit(ctx.connection, day) else "NONE"


def _write(
    ctx: Context,
    *,
    entry_date: date,
    kind: EntryKind,
    lines: Sequence[dict[str, Any]],
    **extra: Any,
) -> str:
    c, e = ctx.connection, schema.journal_entry
    entry_id = new_id()
    c.execute(
        e.insert().values(
            id=entry_id,
            year=entry_date.year,
            entry_date=entry_date.isoformat(),
            kind=kind,
            state="BUILDING",
            actor=ctx.actor,
            **extra,
        )
    )
    for no, line in enumerate(lines, 1):
        c.execute(
            schema.journal_line.insert().values(id=new_id(), entry_id=entry_id, line_no=no, **line)
        )
    last = select(func.coalesce(func.max(e.c.entry_no), 0)).where(e.c.year == entry_date.year)
    c.execute(
        e.update()
        .where(e.c.id == entry_id)
        .values(state="POSTED", entry_no=c.execute(last).scalar_one() + 1, posted_at=now_utc())
    )
    return entry_id


# 訂正と取り消し


def reverse(ctx: Context, entry_id: str, reason: str) -> str:
    """反対仕訳を追加し、取引との対応を外す。"""
    c, e, x = ctx.connection, schema.journal_entry, schema.journal_line
    entry = c.execute(select(e).where(e.c.id == entry_id)).one()
    open_year(ctx, date.fromisoformat(entry.entry_date))
    if c.execute(select(e.c.id).where(e.c.reverses_entry_id == entry_id)).first():
        raise conflict("already_reversed", "この仕訳は、すでに打ち消されています")
    settled = c.execute(
        select(x.c.entry_id)
        .where(x.c.settles_line_id.in_(select(x.c.id).where(x.c.entry_id == entry_id)))
        .distinct()
    ).scalars()
    active = [i for i in settled if not _is_reversed(ctx, i)]
    if active:
        raise conflict(
            "has_settlements",
            "この仕訳を決済した仕訳があります。先に取り消してください",
            entry_ids=active,
        )
    copied = [
        c_.name
        for c_ in x.columns
        if c_.name not in ("id", "entry_id", "line_no", "side", "settles_line_id")
    ]
    lines = [
        {"side": OPPOSITE[row.side], **{n: row._mapping[n] for n in copied}}
        for row in c.execute(select(x).where(x.c.entry_id == entry_id).order_by(x.c.line_no))
    ]
    reversal_id = _write(
        ctx,
        entry_date=date.fromisoformat(entry.entry_date),
        kind="REVERSAL",
        lines=lines,
        description=entry.description,
        reverses_entry_id=entry_id,
        reason=reason,
    )
    p = schema.transaction_posting
    c.execute(
        p.update()
        .where(p.c.journal_entry_id == entry_id, p.c.released_at.is_(None))
        .values(released_at=now_utc())
    )
    return reversal_id


def _is_reversed(ctx: Context, entry_id: str) -> bool:
    e = schema.journal_entry
    return bool(
        ctx.connection.execute(select(e.c.id).where(e.c.reverses_entry_id == entry_id)).first()
    )


def changeable(ctx: Context, entry_id: str) -> JournalEntry:
    """この API で訂正と取り消しができる仕訳。"""
    entry = get_entry(ctx, entry_id)
    if entry.managed_by and not entry.reversed_by:
        title, path = _MANAGERS[entry.managed_by.kind]
        raise conflict("managed_entry", title, managed_by=path.format(entry.managed_by.id))
    if entry.kind == "REVERSAL":
        raise conflict("already_reversed", "反対仕訳は取り消せません。仕訳を新しく登録してください")
    return entry


# 証憑


def link_documents(ctx: Context, entry_id: str, document_ids: Iterable[str]) -> None:
    d, k = schema.document, schema.document_link
    for document_id in dict.fromkeys(document_ids):
        row = ctx.connection.execute(select(d).where(d.c.id == document_id)).one_or_none()
        if row is None or row.voided_at or row.kind == "IMPORT_FILE":
            raise unprocessable(
                "document_not_usable",
                "結び付けられない証憑があります",
                [("/document_ids", "登録済みで、無効にしていない証憑を選んでください")],
            )
        linked = select(k.c.id).where(
            k.c.document_id == document_id,
            k.c.journal_entry_id == entry_id,
            k.c.unlinked_at.is_(None),
        )
        if not ctx.connection.execute(linked).first():
            ctx.connection.execute(
                k.insert().values(
                    id=new_id(),
                    document_id=document_id,
                    journal_entry_id=entry_id,
                    linked_at=now_utc(),
                    linked_by=ctx.actor,
                )
            )


# 参照


def get_entry(ctx: Context, entry_id: str) -> JournalEntry:
    found = load_entries(ctx, [entry_id])
    if not found:
        raise not_found("仕訳")
    return found[0]


def load_entries(ctx: Context, ids: Sequence[str]) -> list[JournalEntry]:
    """ids の順に、関係するデータと一緒に読む。"""
    if not ids:
        return []
    c = ctx.connection
    e, x = schema.journal_entry, schema.journal_line
    a, p, t = schema.account, schema.partner, schema.tax_category
    entries = {r.id: r for r in c.execute(select(e).where(e.c.id.in_(ids), e.c.state == "POSTED"))}
    lines: dict[str, list[JournalLine]] = defaultdict(list)
    query = (
        select(
            x,
            a.c.name.label("account_name"),
            p.c.name.label("partner_name"),
            t.c.name.label("tax_category_name"),
            x.c.amount.label("gross_amount"),
        )
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(p, p.c.id == x.c.partner_id)
        .outerjoin(t, t.c.code == x.c.tax_category_code)
        .where(x.c.entry_id.in_(ids))
        .order_by(x.c.entry_id, x.c.line_no)
    )
    for r in c.execute(query):
        lines[r.entry_id].append(
            JournalLine.model_validate({n: r._mapping[n] for n in JournalLine.model_fields})
        )
    for found in lines.values():
        taxes = {n.tax_parent_line_no: n.amount for n in found if n.tax_parent_line_no}
        for n in found:
            n.gross_amount += taxes.get(n.line_no, 0)
    related = {i for r in entries.values() for i in (r.reverses_entry_id, r.corrects_entry_id) if i}
    refs = {
        r.id: EntryRef(id=r.id, entry_no=r.entry_no)
        for r in c.execute(select(e.c.id, e.c.entry_no).where(e.c.id.in_(related)))
    }
    pointing = c.execute(
        select(e.c.id, e.c.entry_no, e.c.reverses_entry_id, e.c.corrects_entry_id).where(
            or_(e.c.reverses_entry_id.in_(ids), e.c.corrects_entry_id.in_(ids))
        )
    ).all()
    reversed_by = {r.reverses_entry_id: EntryRef(id=r.id, entry_no=r.entry_no) for r in pointing}
    corrected_by = {r.corrects_entry_id: EntryRef(id=r.id, entry_no=r.entry_no) for r in pointing}
    documents = _documents(ctx, ids)
    transactions = _transactions(ctx, ids)
    managers = _managers(ctx, entries)
    return [
        JournalEntry(
            id=r.id,
            year=r.year,
            entry_no=r.entry_no,
            entry_date=r.entry_date,
            kind=r.kind,
            adjustment_type=r.adjustment_type,
            target_year=r.target_year,
            description=r.description,
            amount=sum(x.amount for x in lines[r.id] if x.side == "DEBIT"),
            lines=lines[r.id],
            reason=r.reason,
            actor=r.actor,
            posted_at=r.posted_at,
            reverses=refs.get(r.reverses_entry_id),
            reversed_by=reversed_by.get(r.id),
            corrects=refs.get(r.corrects_entry_id),
            corrected_by=corrected_by.get(r.id),
            documents=documents[r.id],
            transactions=transactions[r.id],
            managed_by=managers.get(r.id),
            is_changeable=r.kind != "REVERSAL" and r.id not in reversed_by and r.id not in managers,
        )
        for r in (entries[i] for i in ids if i in entries)
    ]


def gross_lines(entry: JournalEntry) -> list[JournalLine]:
    """入力したときの税込の行。税抜経理で分けた消費税の行を、本体に戻す。"""
    return [
        x.model_copy(update={"amount": x.gross_amount})
        for x in entry.lines
        if x.tax_parent_line_no is None
    ]


def _managers(ctx: Context, entries: Mapping[str, Row[Any]]) -> dict[str, EntryManager]:
    found = {
        r.id: EntryManager(kind="OPENING", id=str(r.year))
        for r in entries.values()
        if r.kind == "OPENING"
    }
    for row in entries.values():
        if row.adjustment_type in ("DEPRECIATION", "APPORTIONMENT"):
            found[row.id] = EntryManager(kind=row.adjustment_type, id=str(row.target_year))
    a, d, x = schema.fixed_asset, schema.fixed_asset_disposal, schema.fixed_asset_disposal_entry
    v, s = schema.invoice, schema.settlement
    ids = list(entries)
    queries: tuple[tuple[ManagerKind, Any], ...] = (
        ("INVOICE", select(v.c.journal_entry_id, v.c.id).where(v.c.journal_entry_id.in_(ids))),
        ("SETTLEMENT", select(s.c.journal_entry_id, s.c.id).where(s.c.journal_entry_id.in_(ids))),
        (
            "ASSET",
            select(a.c.acquisition_entry_id, a.c.id).where(
                a.c.acquisition_entry_id.in_(ids), a.c.is_converted == 1
            ),
        ),
        (
            "DISPOSAL",
            select(x.c.journal_entry_id, d.c.asset_id)
            .join(d, d.c.id == x.c.disposal_id)
            .where(x.c.journal_entry_id.in_(ids)),
        ),
    )
    for kind, query in queries:
        for entry_id, owner in ctx.connection.execute(query):
            found[entry_id] = EntryManager(kind=kind, id=owner)
    return found


def _documents(ctx: Context, ids: Sequence[str]) -> Mapping[str, list[LinkedDocument]]:
    d, k = schema.document, schema.document_link
    found: dict[str, list[LinkedDocument]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(k.c.journal_entry_id, d.c.id, d.c.file_name, d.c.media_type)
        .join(d, d.c.id == k.c.document_id)
        .where(k.c.journal_entry_id.in_(ids), k.c.unlinked_at.is_(None), d.c.voided_at.is_(None))
        .order_by(k.c.linked_at, k.c.id)
    ):
        found[r.journal_entry_id].append(
            LinkedDocument(id=r.id, file_name=r.file_name, media_type=r.media_type)
        )
    return found


def _transactions(ctx: Context, ids: Sequence[str]) -> Mapping[str, list[LinkedTransaction]]:
    g, k, s, i = (
        schema.transaction_posting,
        schema.transaction_link,
        schema.source_line,
        schema.import_source,
    )
    t = schema.transaction
    found: dict[str, list[LinkedTransaction]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(g.c.journal_entry_id, t.c.id, i.c.name, s.c.line_date, s.c.direction, s.c.amount)
        .join(t, or_(t.c.id == g.c.transaction_id, t.c.merged_into_id == g.c.transaction_id))
        .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
        .join(s, s.c.id == k.c.source_line_id)
        .join(i, and_(i.c.id == s.c.source_id, i.c.nature == "LEDGER"))
        .where(g.c.journal_entry_id.in_(ids), g.c.released_at.is_(None))
        .order_by(s.c.line_date, s.c.id)
    ):
        found[r.journal_entry_id].append(
            LinkedTransaction(
                id=r.id,
                source_name=r.name,
                line_date=r.line_date,
                signed_amount=r.amount if r.direction == "IN" else -r.amount,
            )
        )
    return found


class EntryQuery(Input):
    date_from: date | None = None
    date_to: date | None = None
    min_amount: int | None = None
    max_amount: int | None = None
    partner_id: str | None = None
    account_code: str | None = None
    account_category: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"] | None = None
    posted_from: date | None = None
    posted_to: date | None = None
    has_document: bool | None = None
    actor: str | None = None
    q: str | None = None
    # 訂正と取り消しで打ち消された仕訳と、反対仕訳を除く
    effective_only: bool = False
    # この中の仕訳だけに絞る
    ids: frozenset[str] | None = None


def search_entries(ctx: Context, query: EntryQuery, cursor: str | None, limit: int) -> EntryPage:
    c, e, x, a = ctx.connection, schema.journal_entry, schema.journal_line, schema.account
    where: list[ColumnElement[bool]] = [e.c.state == "POSTED"]
    if query.date_from:
        where.append(e.c.entry_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(e.c.entry_date <= query.date_to.isoformat())
    # 入力日時は UTC で持つので、日本時間の日付の境目に直して比べる
    if query.posted_from:
        where.append(func.date(e.c.posted_at, "+9 hours") >= query.posted_from.isoformat())
    if query.posted_to:
        where.append(func.date(e.c.posted_at, "+9 hours") <= query.posted_to.isoformat())
    if query.actor:
        where.append(e.c.actor == query.actor)
    if query.q:
        where.append(e.c.description.contains(query.q, autoescape=True))
    on_line: list[ColumnElement[bool]] = []
    if query.min_amount is not None:
        on_line.append(x.c.amount >= query.min_amount)
    if query.max_amount is not None:
        on_line.append(x.c.amount <= query.max_amount)
    if query.partner_id:
        on_line.append(x.c.partner_id == query.partner_id)
    if query.account_code:
        on_line.append(x.c.account_code == query.account_code)
    if query.account_category:
        on_line.append(a.c.category == query.account_category)
    if on_line:
        where.append(exists().where(x.c.entry_id == e.c.id, a.c.code == x.c.account_code, *on_line))
    if query.has_document is not None:
        k, d = schema.document_link, schema.document
        linked = exists().where(
            k.c.journal_entry_id == e.c.id,
            k.c.unlinked_at.is_(None),
            d.c.id == k.c.document_id,
            d.c.voided_at.is_(None),
        )
        where.append(linked if query.has_document else ~linked)
    if query.ids is not None:
        where.append(e.c.id.in_(query.ids))
    if query.effective_only:
        other = e.alias()
        where += [e.c.kind != "REVERSAL", ~exists().where(other.c.reverses_entry_id == e.c.id)]

    total = c.execute(select(func.count()).select_from(e).where(*where)).scalar_one()
    order = (e.c.entry_date, e.c.entry_no, e.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = c.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return EntryPage(
        items=load_entries(ctx, [r.id for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def _by_key(ctx: Context, table: Any, key: str, values: set[str] | None) -> dict[str, Row[Any]]:
    query = select(table)
    if values is not None:
        query = query.where(table.c[key].in_(values))
    return {r._mapping[key]: r for r in ctx.connection.execute(query)}
