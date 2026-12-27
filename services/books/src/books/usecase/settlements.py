"""入金と請求の消込。"""

import heapq
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import select

from books.domain.names import normalize_or_none
from books.store import schema
from books.usecase import journal, masters, receivables, transactions
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT, VoidInput

# 振込手数料とみなす差額の上限。一般的な振込手数料を含み、請求の誤りを見逃しにくい額とする
MAX_FEE = 1000
MAX_CANDIDATES = 5
# 組み合わせを探す請求の数の上限。これより多ければ、古いものから選ぶ
MAX_COMBINED = 12

# 貸倒れの行に付けられる税区分
BAD_DEBT_CATEGORIES = {
    "bad_debt_taxable_standard",
    "bad_debt_taxable_reduced_food",
    "bad_debt_taxable_reduced_news",
    "purchase_out_of_scope",
}

Amount = Field(default=0, ge=0, le=MAX_AMOUNT)


class AllocationInput(Input):
    invoice_id: str
    cash_amount: int = Amount
    withholding_amount: int = Amount
    fee_amount: int = Amount
    bad_debt_amount: int = Amount

    @property
    def total(self) -> int:
        return self.cash_amount + self.withholding_amount + self.fee_amount + self.bad_debt_amount

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if self.total == 0:
            raise ValueError("割り当ての額を入力してください")
        return self


class ExtraLine(Input):
    """請求より多い入金の、相手科目。"""

    account_code: str
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    partner_id: str | None = None
    tax_category_code: str | None = None


class SettlementInput(Input):
    # 口座への入金で指定する
    transaction_id: str | None = None
    # 現金の受取などで、入金した科目を指定する
    cash_account_code: str | None = None
    settled_on: date = Field(strict=False)
    allocations: list[AllocationInput] = Field(min_length=1, max_length=50)
    extra_lines: list[ExtraLine] = Field(default=[], max_length=20)
    # 差し引かれた振込手数料を、支払手数料でなく、売上の値引きとして扱う
    fee_is_discount: bool = False
    # 支払手数料にするときの、控除の根拠。省くと、適格請求書は無いものとする
    fee_invoice_status: journal.InvoiceStatus | None = None
    # 帳簿の開始より前の請求を貸倒れにするときの、税区分
    bad_debt_tax_category_code: str | None = None
    # この入金と同じ動きを表さないと確認した、登録済みの仕訳
    acknowledged_entry_ids: list[str] = Field(default=[], max_length=50)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if self.transaction_id and self.cash_account_code:
            raise ValueError("取引と、入金した科目の、どちらか 1 つを指定してください")
        cash = sum(a.cash_amount for a in self.allocations) + sum(
            x.amount for x in self.extra_lines
        )
        if not self.transaction_id and not self.cash_account_code and cash:
            raise ValueError("貸倒れだけの消込では、入金の額を 0 にしてください")
        if len({a.invoice_id for a in self.allocations}) != len(self.allocations):
            raise ValueError("同じ請求が 2 回あります")
        return self


class Settlement(Output):
    id: str
    transaction_id: str | None
    settled_on: date
    voided_at: str | None


class SettlementResult(Output):
    settlement: Settlement
    entry: journal.JournalEntry
    invoices: list[receivables.Invoice]


class Candidate(Output):
    """入金の額に一致する、請求の組。"""

    partner_id: str
    partner_name: str
    allocations: list[CandidateAllocation]
    # 差額を振込手数料とみなした
    has_fee: bool
    # 相手の名前が、取引先の別名と一致する
    is_name_matched: bool


class CandidateAllocation(Output):
    invoice_id: str
    invoice_no: str | None
    accrual_date: date
    cash_amount: int
    withholding_amount: int
    fee_amount: int


class CandidateList(Output):
    # 相手の名前から分かる取引先
    partner_id: str | None
    candidates: list[Candidate]


# 登録


def settle(ctx: Context, data: SettlementInput) -> SettlementResult:
    receivable = masters.role_account(ctx, "RECEIVABLE").code
    for i, line in enumerate(data.extra_lines):
        if line.account_code == receivable:
            raise unprocessable(
                "invalid_extra_line",
                "請求より多い入金の科目を確かめてください",
                [(f"/extra_lines/{i}/account_code", "売掛金は、請求の割り当てで減らしてください")],
            )
    invoices = _invoices(ctx, data)
    account, received = _received(ctx, data)
    allocated = sum(a.cash_amount for a in data.allocations)
    extra = sum(x.amount for x in data.extra_lines)
    if received is not None and allocated + extra != received:
        raise unprocessable(
            "cash_amount_mismatch",
            "割り当ての合計が、入金の額と一致しません",
            [("/allocations", f"差額 {abs(received - allocated - extra):,} 円")],
        )
    lines = _lines(ctx, data, invoices, account, allocated + extra)
    names = list(dict.fromkeys(x.partner_name for x in invoices))
    is_loss_only = account is None
    entry_id = journal.post(
        ctx,
        journal.EntryContent(
            entry_date=data.settled_on,
            description=f"{'、'.join(names)} {'貸倒れ' if is_loss_only else '売掛金の入金'}"[:200],
            lines=lines,
        ),
        kind="NORMAL",
    )
    if data.transaction_id:
        transactions.attach(ctx, data.transaction_id, entry_id, created=True)
    settlement_id = new_id()
    ctx.connection.execute(
        schema.settlement.insert().values(
            id=settlement_id,
            transaction_id=data.transaction_id,
            settled_on=data.settled_on.isoformat(),
            journal_entry_id=entry_id,
            created_at=now_utc(),
            actor=ctx.actor,
        )
    )
    for a in data.allocations:
        ctx.connection.execute(
            schema.settlement_allocation.insert().values(
                settlement_id=settlement_id, **a.model_dump()
            )
        )
    return _result(ctx, settlement_id)


def _invoices(ctx: Context, data: SettlementInput) -> list[receivables.Invoice]:
    """割り当ての順の請求。残高を超える割り当ては、エラーにする。"""
    found = []
    errors = []
    for i, a in enumerate(data.allocations):
        invoice = receivables.get_invoice(ctx, a.invoice_id)
        if invoice.voided_at:
            raise conflict("invoice_voided", "取り消した請求が含まれています")
        if data.settled_on < invoice.accrual_date:
            raise unprocessable(
                "settled_before_accrual",
                "売上の発生日より前の入金です。前受金として仕訳してください",
                [("/settled_on", f"{invoice.accrual_date} 以後の日にしてください")],
            )
        if a.total > invoice.balance_amount:
            errors.append(
                (f"/allocations/{i}", f"残高の {invoice.balance_amount:,} 円までにしてください")
            )
        found.append(invoice)
    if errors:
        raise unprocessable("over_allocated", "割り当てが、請求の残高を超えています", errors)
    return found


def _received(ctx: Context, data: SettlementInput) -> tuple[str | None, int | None]:
    """入金した科目と額。額は、取引があるときだけ決まる。"""
    if data.transaction_id is None:
        if data.cash_account_code:
            _check_cash_account(ctx, data.cash_account_code)
        return data.cash_account_code, None
    transaction = transactions.get(ctx, data.transaction_id)
    if transaction.entry:
        raise conflict(
            "already_posted", "この取引には仕訳があります", entry_id=transaction.entry.id
        )
    if transaction.is_merged or transaction.direction != "IN":
        raise unprocessable(
            "not_a_receipt",
            "入金の取引ではありません",
            [("/transaction_id", "入金を選んでください")],
        )
    if any(x.line_date.year != data.settled_on.year for x in transaction.ledger_lines):
        raise unprocessable(
            "entry_date_year_mismatch",
            "入金日が、明細と違う年です",
            [("/settled_on", "明細と同じ年の日にしてください")],
        )
    transactions.check_duplicates(ctx, transaction, data.acknowledged_entry_ids)
    return transaction.ledger_lines[0].account_code, transaction.amount


def _check_cash_account(ctx: Context, code: str) -> None:
    account = masters.check_account_code(ctx, code, "/cash_account_code")
    i = schema.import_source
    is_ledger = ctx.connection.execute(
        select(i.c.id).where(i.c.ledger_account_code == code)
    ).first()
    if (
        account.category not in ("ASSET", "LIABILITY", "EQUITY")
        or account.system_role == "RECEIVABLE"
        or is_ledger
    ):
        raise unprocessable(
            "invalid_cash_account",
            "入金した科目を確かめてください",
            [
                (
                    "/cash_account_code",
                    "明細を取り込む口座では、入金の取引を選んでください"
                    if is_ledger
                    else "現金などの科目を選んでください",
                )
            ],
        )


def _lines(
    ctx: Context,
    data: SettlementInput,
    invoices: Sequence[receivables.Invoice],
    account: str | None,
    received: int,
) -> list[journal.LineInput]:
    receivable = masters.role_account(ctx, "RECEIVABLE").code
    withholding = masters.role_account(ctx, "OWNER_DRAW_WITHHOLDING").code
    debits = []
    credits = []
    if account and received:
        debits.append(journal.LineInput(side="DEBIT", account_code=account, amount=received))
    for a, invoice in zip(data.allocations, invoices, strict=True):
        if a.withholding_amount:
            debits.append(
                journal.LineInput(
                    side="DEBIT",
                    account_code=withholding,
                    amount=a.withholding_amount,
                    partner_id=invoice.partner_id,
                )
            )
        if a.fee_amount:
            debits += _fee_lines(ctx, data, a.fee_amount, invoice)
        if a.bad_debt_amount:
            debits += _bad_debt_lines(ctx, data, a.bad_debt_amount, invoice)
        credits.append(
            journal.LineInput(
                side="CREDIT",
                account_code=receivable,
                amount=a.total,
                partner_id=invoice.partner_id,
                memo=invoice.invoice_no,
            )
        )
    credits += [journal.LineInput(side="CREDIT", **x.model_dump()) for x in data.extra_lines]
    return [*debits, *credits]


def _fee_lines(
    ctx: Context, data: SettlementInput, amount: int, invoice: receivables.Invoice
) -> list[journal.LineInput]:
    if not data.fee_is_discount:
        # 請求先に立て替えてもらった手数料なので、請求先からの仕入になる
        status = data.fee_invoice_status or journal.default_invoice_status(
            ctx, invoice.partner_id, data.settled_on
        )
        if data.fee_invoice_status is None and status == "QUALIFIED":
            # 登録番号があるだけでは、請求先の適格請求書を受け取ったことにならない
            status = "NONE"
        return [
            journal.LineInput(
                side="DEBIT",
                account_code="fees",
                amount=amount,
                partner_id=invoice.partner_id,
                tax_category_code="purchase_taxable_standard",
                invoice_status=status,
            )
        ]
    if invoice.is_opening:
        raise unprocessable(
            "discount_not_allowed",
            "帳簿の開始日より前の請求では、手数料を売上の値引きにできません",
            [("/fee_is_discount", "支払手数料にしてください")],
        )
    lines = []
    for sale, part in _split(invoice, amount):
        tax = sale.tax_category_code or ""
        is_taxable = tax.startswith("sale_taxable_")
        lines.append(
            journal.LineInput(
                side="DEBIT",
                account_code=sale.account_code,
                amount=part,
                partner_id=invoice.partner_id,
                tax_category_code=tax.replace("sale_", "sale_return_", 1) if is_taxable else tax,
                # 値引きは、売上のときの税率で差し引く
                tax_date=invoice.accrual_date if is_taxable else None,
            )
        )
    return lines


def _split(invoice: receivables.Invoice, amount: int) -> list[tuple[receivables.SalesLine, int]]:
    """売上の行の額の割合で分ける。端数は、最後の行に入れる。"""
    parts = []
    rest = amount
    for i, sale in enumerate(invoice.sales_lines, 1):
        is_last = i == len(invoice.sales_lines)
        part = rest if is_last else amount * sale.amount // invoice.total_amount
        rest -= part
        if part:
            parts.append((sale, part))
    return parts


def _bad_debt_lines(
    ctx: Context, data: SettlementInput, amount: int, invoice: receivables.Invoice
) -> list[journal.LineInput]:
    """売上の税区分ごとに分けた、貸倒れの行。"""
    parts: dict[str, int] = defaultdict(int)
    if invoice.is_opening:
        if not data.bad_debt_tax_category_code:
            raise unprocessable(
                "bad_debt_tax_category_required",
                "帳簿の開始日より前の請求です。貸倒れの税区分を選んでください",
                [("/bad_debt_tax_category_code", "必須です")],
            )
        if data.bad_debt_tax_category_code not in BAD_DEBT_CATEGORIES:
            raise unprocessable(
                "invalid_bad_debt_tax_category",
                "貸倒れに使えない税区分です",
                [("/bad_debt_tax_category_code", "課税売上の貸倒れか、不課税を選んでください")],
            )
        parts[data.bad_debt_tax_category_code] = amount
    else:
        for sale, part in _split(invoice, amount):
            parts[_bad_debt_category(sale.tax_category_code)] += part
    bad_debts = _bad_debt_account(ctx)
    return [
        journal.LineInput(
            side="DEBIT",
            account_code=bad_debts,
            amount=part,
            partner_id=invoice.partner_id,
            tax_category_code=category,
            # 課税売上の貸倒れは、売上のときの税率で控除する
            tax_date=invoice.accrual_date if category.startswith("bad_debt_") else None,
        )
        for category, part in parts.items()
    ]


def _bad_debt_category(sale: str | None) -> str:
    """売上の税区分に対応する、貸倒れの税区分。課税売上でなければ、不課税とする。"""
    prefix = "sale_taxable_"
    if sale and sale.startswith(prefix):
        return "bad_debt_taxable_" + sale.removeprefix(prefix)
    return "purchase_out_of_scope"


def _bad_debt_account(ctx: Context) -> str:
    a = schema.account
    return str(
        ctx.connection.execute(
            select(a.c.code)
            .where(a.c.report_line == "BAD_DEBTS", a.c.is_active == 1)
            .order_by(a.c.code != "bad_debts", a.c.sort_order)
            .limit(1)
        ).scalar_one()
    )


def _result(ctx: Context, settlement_id: str) -> SettlementResult:
    s, a = schema.settlement, schema.settlement_allocation
    row = ctx.connection.execute(select(s).where(s.c.id == settlement_id)).one()
    ids = ctx.connection.execute(
        select(a.c.invoice_id).where(a.c.settlement_id == settlement_id).order_by(a.c.invoice_id)
    ).scalars()
    return SettlementResult(
        settlement=Settlement(
            id=row.id,
            transaction_id=row.transaction_id,
            settled_on=row.settled_on,
            voided_at=row.voided_at,
        ),
        entry=journal.get_entry(ctx, row.journal_entry_id),
        invoices=[receivables.get_invoice(ctx, i) for i in ids],
    )


def void(ctx: Context, settlement_id: str, data: VoidInput) -> SettlementResult:
    """反対仕訳を作り、割り当てを無効にする。もとの取引は、未仕訳に戻る。"""
    s = schema.settlement
    row = ctx.connection.execute(select(s).where(s.c.id == settlement_id)).one_or_none()
    if row is None:
        raise not_found("消込")
    if row.voided_at:
        raise conflict("already_reversed", "この消込は、取り消し済みです")
    journal.reverse(ctx, row.journal_entry_id, data.reason)
    values = {"voided_at": now_utc(), "void_reason": data.reason}
    ctx.connection.execute(s.update().where(s.c.id == settlement_id).values(**values))
    ctx.audit("settlement", settlement_id, "VOID", None, values)
    return _result(ctx, settlement_id)


# 候補


@dataclass(frozen=True)
class _Book:
    """候補を探すために、1 回だけ読むデータ。"""

    invoices: list[receivables.Invoice]
    # 正規化した名前から、取引先の ID
    partners: dict[str, set[str]]


def _read(ctx: Context) -> _Book:
    a, p = schema.partner_alias, schema.partner
    partners: dict[str, set[str]] = defaultdict(set)
    for partner_id, alias in ctx.connection.execute(select(a.c.partner_id, a.c.alias_norm)):
        partners[alias].add(partner_id)
    for r in ctx.connection.execute(select(p.c.id, p.c.name, p.c.name_kana)):
        for name in (normalize_or_none(r.name), normalize_or_none(r.name_kana)):
            if name:
                partners[name].add(r.id)
    return _Book(receivables.open_invoices(ctx, date.max), partners)


def _matched(book: _Book, transaction: transactions.Transaction) -> set[str]:
    raw = [n for x in transaction.ledger_lines for n in (x.counterparty, x.description)]
    raw += [n for x in transaction.detail_lines for n in (x.counterparty, x.description)]
    names = {n for n in map(normalize_or_none, raw) if n}
    return {partner for name in names for partner in book.partners.get(name, ())}


def matched_partners(ctx: Context, transaction: transactions.Transaction) -> set[str]:
    """相手の名前が、名前か別名と一致する取引先。"""
    return _matched(_read(ctx), transaction)


def suggest(ctx: Context, transaction_id: str) -> CandidateList:
    return candidates(ctx, transactions.get(ctx, transaction_id))


def candidates(ctx: Context, transaction: transactions.Transaction) -> CandidateList:
    """入金の額と一致する、同じ取引先の請求の組。"""
    return _candidates(_read(ctx), transaction)


@dataclass(frozen=True)
class _Match:
    """入金の額に合う、1 つの取引先の請求の組。"""

    invoices: Sequence[receivables.Invoice]
    # 請求ごとに引く、源泉徴収の額
    taxes: Sequence[int]
    fee: int
    is_name_matched: bool

    def output(self) -> Candidate:
        rests = [x.balance_amount - t for x, t in zip(self.invoices, self.taxes, strict=True)]
        # 手数料は、額の最も大きい請求から引く
        largest = rests.index(max(rests))
        return Candidate(
            partner_id=self.invoices[0].partner_id,
            partner_name=self.invoices[0].partner_name,
            allocations=[
                CandidateAllocation(
                    invoice_id=x.id,
                    invoice_no=x.invoice_no,
                    accrual_date=x.accrual_date,
                    cash_amount=rests[i] - (self.fee if i == largest else 0),
                    withholding_amount=self.taxes[i],
                    fee_amount=self.fee if i == largest else 0,
                )
                for i, x in enumerate(self.invoices)
            ],
            has_fee=self.fee > 0,
            is_name_matched=self.is_name_matched,
        )


def _candidates(book: _Book, transaction: transactions.Transaction) -> CandidateList:
    matched = _matched(book, transaction)
    found = heapq.nsmallest(
        MAX_CANDIDATES,
        _matches(book, transaction, matched),
        key=lambda m: (
            not m.is_name_matched,
            m.fee > 0,
            len(m.invoices),
            [x.accrual_date for x in m.invoices],
        ),
    )
    return CandidateList(
        partner_id=next(iter(matched)) if len(matched) == 1 else None,
        candidates=[m.output() for m in found],
    )


def _matches(
    book: _Book, transaction: transactions.Transaction, matched: set[str]
) -> Iterable[_Match]:
    if transaction.entry or transaction.direction != "IN" or transaction.is_merged:
        return
    by_partner: dict[str, list[receivables.Invoice]] = defaultdict(list)
    for invoice in book.invoices:
        if invoice.accrual_date <= transaction.line_date:
            by_partner[invoice.partner_id].append(invoice)
    for partner_id, found in by_partner.items():
        invoices = found[:MAX_COMBINED]
        withheld = [receivables.expected_withholding(x) for x in invoices]
        for with_tax in (True, False) if any(withheld) else (False,):
            taxes = withheld if with_tax else [0] * len(invoices)
            rests = [x.balance_amount - tax for x, tax in zip(invoices, taxes, strict=True)]
            for group in _groups(rests, transaction.amount):
                if with_tax and not any(taxes[i] for i in group):
                    # 源泉徴収の無い組は、もう一方の探し方で見つける
                    continue
                fee = sum(rests[i] for i in group) - transaction.amount
                if fee < max(rests[i] for i in group):
                    yield _Match(
                        [invoices[i] for i in group],
                        [taxes[i] for i in group],
                        fee,
                        partner_id in matched,
                    )


def _groups(rests: Sequence[int], received: int) -> Iterable[tuple[int, ...]]:
    """合計が、入金の額から手数料の上限を足した額までに入る組。届かない枝は調べない。"""
    remaining = [sum(rests[i:]) for i in range(len(rests) + 1)]

    def walk(start: int, total: int, chosen: tuple[int, ...]) -> Iterable[tuple[int, ...]]:
        if chosen and received <= total <= received + MAX_FEE:
            yield chosen
        for i in range(start, len(rests)):
            if total + remaining[i] < received:
                return
            if total + rests[i] <= received + MAX_FEE:
                yield from walk(i + 1, total + rests[i], (*chosen, i))

    return walk(0, 0, ())


class ReceiptList(Output):
    items: list[transactions.Transaction]


def receipts(ctx: Context) -> ReceiptList:
    """残高のある請求への入金と思われる、未仕訳の入金。"""
    book = _read(ctx)
    if not book.invoices:
        return ReceiptList(items=[])
    query = transactions.TransactionQuery(status="unposted", direction="IN")
    return ReceiptList(
        items=[
            x
            for x in transactions.search_all(ctx, query)
            if _has_open_invoice(book, x) or any(True for _ in _matches(book, x, set()))
        ]
    )


def has_open_invoice(ctx: Context, transaction: transactions.Transaction) -> bool:
    """相手が、残高のある請求を持つ取引先か。"""
    return _has_open_invoice(_read(ctx), transaction)


def _has_open_invoice(book: _Book, transaction: transactions.Transaction) -> bool:
    partners = _matched(book, transaction)
    return any(
        x.partner_id in partners and x.accrual_date <= transaction.line_date for x in book.invoices
    )
