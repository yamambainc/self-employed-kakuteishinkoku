"""仕訳の候補と、自動の確定。"""

from datetime import date
from typing import Literal

from service_platform.api import Output
from service_platform.problems import Problem
from sqlalchemy import exists, func, select

from books.domain.names import normalize_or_none
from books.store import schema
from books.usecase import (
    apportionment,
    documents,
    journal,
    liabilities,
    masters,
    settlements,
    transactions,
)
from books.usecase.context import Context

Reason = Literal["REFUND", "TRANSFER", "SETTLEMENT", "PAYMENT", "RULE", "DOCUMENT", "HISTORY"]
OUT_DOCUMENTS = ("RECEIPT", "INVOICE_RECEIVED")
IN_DOCUMENTS = ("INVOICE_ISSUED",)
TRANSFER_DAYS = 3
REFUND_DAYS = 180
REFUND_CANDIDATES = 5


class SuggestedLine(Output):
    side: journal.Side
    account_code: str
    amount: int
    partner_id: str | None = None
    tax_category_code: str | None = None
    settles_line_id: str | None = None
    tax_date: date | None = None
    invoice_status: journal.InvoiceStatus | None = None


class Suggestion(Output):
    reason: Reason
    title: str
    reason_detail: str
    description: str | None = None
    partner_id: str | None = None
    # 科目を決められない候補では空
    lines: list[SuggestedLine] = []
    document_ids: list[str] = []
    # 口座間の移動の、もう一方の取引
    other_transaction_id: str | None = None
    # 未払金などを計上した仕訳
    accrual_entry_id: str | None = None
    # 返金の、元の支払いの取引
    related_transaction_id: str | None = None


class SuggestionList(Output):
    # 計上済みの未払金などのうち、額が一致するもの。経費にするには、確認が要る
    payable_entry_ids: list[str]
    # 登録済みで、この取引と同じ動きを表す可能性がある仕訳
    existing_entry_candidates: list[journal.JournalEntry]
    suggestions: list[Suggestion]


def suggest(ctx: Context, transaction_id: str) -> SuggestionList:
    transaction = transactions.get(ctx, transaction_id)
    if transaction.entry:
        return SuggestionList(existing_entry_candidates=[], suggestions=[], payable_entry_ids=[])
    existing = transactions.existing_entry_ids(ctx, transaction)
    payables = _payables(ctx, transaction)
    return SuggestionList(
        payable_entry_ids=[
            x.entry_id for x in payables if x.remaining_amount == transaction.amount
        ],
        existing_entry_candidates=journal.load_entries(ctx, existing),
        suggestions=[
            *_refunds(ctx, transaction),
            *_transfers(ctx, transaction),
            *_settlements(ctx, transaction),
            *(_payment(ctx, transaction, x) for x in payables),
            *_rules(ctx, transaction),
            *_documents(ctx, transaction),
            *_history(ctx, transaction),
        ],
    )


def _lines(
    ctx: Context,
    transaction: transactions.Transaction,
    account_code: str,
    partner_id: str | None = None,
    tax_category_code: str | None = None,
) -> list[SuggestedLine]:
    """口座の行と、相手の科目の仕訳。支払いのときに按分する科目では、家事の分を分ける。"""
    base = transaction.ledger_lines[0]
    side: journal.Side = "CREDIT" if base.direction == "IN" else "DEBIT"
    rule = apportionment.find(
        apportionment.list_rules(ctx).items, "ENTRY", account_code, partner_id, base.line_date
    )
    business = apportionment.business_part(base.amount, rule) if rule else base.amount
    others = [
        SuggestedLine(
            side=side,
            account_code=account_code,
            amount=business,
            partner_id=partner_id,
            tax_category_code=tax_category_code,
        ),
        SuggestedLine(
            side=side,
            account_code=masters.role_account(ctx, "OWNER_DRAW").code,
            amount=base.amount - business,
        ),
    ]
    others = [x for x in others if x.amount]
    ledger = SuggestedLine(
        side=journal.OPPOSITE[side], account_code=base.account_code, amount=base.amount
    )
    return [*others, ledger] if side == "DEBIT" else [ledger, *others]


def _refunds(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """カードの取消や返金の、元の支払い。承認番号が同じものを先に、額と日付の近い順に並べる。"""
    if not transaction.is_card_refund:
        return []
    base = transaction.ledger_lines[0]
    t, k, x = schema.transaction, schema.transaction_link, schema.source_line
    name = normalize_or_none(base.counterparty)
    is_same_approval = x.c.approval_no == base.approval_no
    rows = ctx.connection.execute(
        select(func.coalesce(t.c.merged_into_id, t.c.id), is_same_approval)
        .join(k, k.c.transaction_id == t.c.id)
        .join(x, x.c.id == k.c.source_line_id)
        .where(
            k.c.unlinked_at.is_(None),
            x.c.source_id == base.source_id,
            x.c.direction == "OUT",
            x.c.amount >= base.amount,
            x.c.line_date <= base.line_date.isoformat(),
            func.julianday(base.line_date.isoformat()) - func.julianday(x.c.line_date)
            <= REFUND_DAYS,
            is_same_approval | ((x.c.counterparty_norm == name) & (x.c.amount == base.amount)),
        )
        .order_by(is_same_approval.desc(), x.c.amount != base.amount, x.c.line_date.desc(), x.c.id)
        .limit(REFUND_CANDIDATES)
    ).all()
    originals = {n.id: n for n in transactions.load(ctx, [r[0] for r in rows])}
    refunded = {
        r[0]: r[1]
        for r in ctx.connection.execute(
            select(t.c.related_transaction_id, func.count())
            .where(
                t.c.related_transaction_id.in_(originals),
                t.c.id != transaction.id,
                t.c.merged_into_id.is_(None),
            )
            .group_by(t.c.related_transaction_id)
        )
    }
    found = []
    for transaction_id, same_approval in rows:
        original = originals[transaction_id]
        what = "承認番号" if same_approval else "店名と金額"
        detail = f"{original.line_date} の {original.amount:,} 円の支払いと、{what}が同じ"
        if count := refunded.get(transaction_id):
            detail += f"。ほかに {count} 件の返金を、この支払いに結び付けてあります"
        lines = _refund_lines(ctx, transaction, original)
        if not lines:
            detail += "。先に、元の支払いを仕訳してください"
        found.append(
            Suggestion(
                reason="REFUND",
                title=f"{original.counterparty or '支払い'}の返金",
                reason_detail=detail,
                description=f"{original.counterparty or ''} 返金".strip(),
                lines=lines,
                related_transaction_id=original.id,
            )
        )
    return found


def _refund_lines(
    ctx: Context, transaction: transactions.Transaction, original: transactions.Transaction
) -> list[SuggestedLine]:
    """元の支払いの仕訳を、返金の額だけ戻す仕訳。元の支払いが未仕訳なら空。"""
    if original.entry is None:
        return []
    base = transaction.ledger_lines[0]
    entry = journal.get_entry(ctx, original.entry.id)
    paid = [n for n in journal.gross_lines(entry) if n.side == "DEBIT"]
    if any(n.account_code == base.account_code for n in paid):
        return []
    total = sum(n.amount for n in paid)
    lines = [SuggestedLine(side="DEBIT", account_code=base.account_code, amount=base.amount)]
    rest = base.amount
    for no, n in enumerate(paid, 1):
        # 端数は、最後の行に入れる
        part = rest if no == len(paid) else base.amount * n.amount // total
        rest -= part
        code = journal.returned_category(n.tax_category_code)
        is_taxable = code is not None and n.tax_amount is not None
        if part:
            lines.append(
                SuggestedLine(
                    side="CREDIT",
                    account_code=n.account_code,
                    amount=part,
                    partner_id=n.partner_id,
                    tax_category_code=code,
                    # 税率と控除の割合は、元の支払いの日のものを使う
                    tax_date=n.tax_date if is_taxable else None,
                    invoice_status=n.invoice_status if is_taxable else None,
                )
            )
    return lines


def _transfers(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """別の口座の、逆向きで同じ額の、日付が近い取引。"""
    if transaction.is_merged:
        return []
    base = transaction.ledger_lines[0]
    t, k = schema.transaction, schema.transaction_link
    x, i = schema.source_line, schema.import_source
    child = t.alias()
    rows = ctx.connection.execute(
        select(t.c.id)
        .join(k, k.c.transaction_id == t.c.id)
        .join(x, x.c.id == k.c.source_line_id)
        .join(i, i.c.id == x.c.source_id)
        .where(
            t.c.merged_into_id.is_(None),
            ~exists().where(child.c.merged_into_id == t.c.id),
            k.c.unlinked_at.is_(None),
            i.c.nature == "LEDGER",
            x.c.source_id != base.source_id,
            x.c.direction != base.direction,
            x.c.amount == base.amount,
            func.substr(x.c.line_date, 1, 4) == str(base.line_date.year),
            func.abs(func.julianday(x.c.line_date) - func.julianday(base.line_date.isoformat()))
            <= TRANSFER_DAYS,
        )
        .order_by(x.c.line_date)
    ).scalars()
    return [
        Suggestion(
            reason="TRANSFER",
            title=f"{other.ledger_lines[0].source_name}との間の移動",
            reason_detail=f"{other.line_date} に、逆向きで同じ額の取引がある",
            other_transaction_id=other.id,
        )
        for other in transactions.load(ctx, list(rows))
    ]


def _settlements(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """残高のある請求への入金。割り当ては、消込の画面で決める。"""
    return [
        Suggestion(
            reason="SETTLEMENT",
            title=f"{c.partner_name}の請求の入金",
            reason_detail="、".join(
                f"{a.accrual_date} {a.invoice_no or ''}".strip() for a in c.allocations
            )
            + (" 手数料が引かれている可能性がある" if c.has_fee else ""),
            partner_id=c.partner_id,
        )
        for c in settlements.candidates(ctx, transaction).candidates
    ]


def _payables(
    ctx: Context, transaction: transactions.Transaction
) -> list[liabilities.OpenLiability]:
    """額が一致するか、取引先が同じ、支払いの残っている計上。"""
    if transaction.direction != "OUT" or transaction.is_merged:
        return []
    partners = settlements.matched_partners(ctx, transaction)
    found = [
        x
        for x in liabilities.open_liabilities(ctx, until=transaction.line_date)
        if x.remaining_amount == transaction.amount
        or (x.partner_id in partners and x.remaining_amount > transaction.amount)
    ]
    return sorted(
        found,
        key=lambda x: (x.partner_id not in partners, x.remaining_amount != transaction.amount),
    )


def _payment(
    ctx: Context, transaction: transactions.Transaction, payable: liabilities.OpenLiability
) -> Suggestion:
    lines = _lines(ctx, transaction, payable.account_code, payable.partner_id)
    return Suggestion(
        reason="PAYMENT",
        title=f"{payable.account_name}の支払い",
        reason_detail=(
            f"{payable.entry_date} の仕訳 {payable.entry_no}"
            f"「{payable.description or payable.partner_name or ''}」の"
            f"残り {payable.remaining_amount:,} 円"
        ),
        description=payable.description or None,
        partner_id=payable.partner_id,
        lines=[lines[0].model_copy(update={"settles_line_id": payable.line_id}), *lines[1:]],
        accrual_entry_id=payable.entry_id,
    )


def _names(transaction: transactions.Transaction) -> list[str]:
    """照合に使う、正規化した相手の名前と摘要。"""
    raw = [n for x in transaction.ledger_lines for n in (x.counterparty, x.description)]
    raw += [n for d in transaction.detail_lines for n in (d.counterparty, d.description)]
    return [n for n in map(normalize_or_none, raw) if n]


def matching_rules(
    ctx: Context, transaction: transactions.Transaction
) -> list[masters.PostingRule]:
    base = transaction.ledger_lines[0]
    names = _names(transaction)
    return [
        r
        for r in masters.list_rules(ctx, active_only=True).items
        if (r.source_id is None or r.source_id == base.source_id)
        and (r.direction is None or r.direction == base.direction)
        and (r.kind_code is None or r.kind_code == base.kind_code)
        and (r.min_amount is None or r.min_amount <= base.amount)
        and (r.max_amount is None or base.amount <= r.max_amount)
        and (r.counterparty_pattern is None or any(r.counterparty_pattern in n for n in names))
    ]


def _rules(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    accounts = {a.code: a.name for a in masters.list_accounts(ctx).items if a.is_active}
    return [
        Suggestion(
            reason="RULE",
            title=accounts[r.account_code],
            reason_detail=f"ルール「{r.name}」に一致",
            description=r.description,
            partner_id=r.partner_id,
            lines=_lines(ctx, transaction, r.account_code, r.partner_id, r.tax_category_code),
        )
        for r in matching_rules(ctx, transaction)
        if r.account_code in accounts
    ]


def _documents(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """金額が一致し、日付が近く、まだ仕訳に結び付いていない証憑。"""
    base = transaction.ledger_lines[0]
    d, p, a = schema.document, schema.partner, schema.account
    rows = ctx.connection.execute(
        select(d, p.c.name.label("partner_name"), a.c.code, a.c.name.label("account_name"))
        .outerjoin(p, p.c.id == d.c.counterparty)
        .outerjoin(a, (a.c.code == p.c.default_account_code) & (a.c.is_active == 1))
        .where(
            d.c.kind.in_(OUT_DOCUMENTS if base.direction == "OUT" else IN_DOCUMENTS),
            d.c.voided_at.is_(None),
            d.c.amount == base.amount,
            func.abs(
                func.julianday(d.c.transaction_date) - func.julianday(base.line_date.isoformat())
            )
            <= transactions.NEAR_DAYS,
            ~documents.has_link(),
        )
        .order_by(d.c.transaction_date, d.c.id)
    )
    return [
        Suggestion(
            reason="DOCUMENT",
            title=r.account_name or r.partner_name,
            reason_detail=f"{r.partner_name}の証憑「{r.file_name}」と、金額と日付が一致",
            partner_id=r.counterparty,
            lines=_lines(ctx, transaction, r.code, r.counterparty) if r.code else [],
            document_ids=[r.id],
        )
        for r in rows
    ]


def _history(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """同じ相手の、最後に確定した仕訳の科目。"""
    base = transaction.ledger_lines[0]
    names = _names(transaction)
    if not names:
        return []
    g, e = schema.transaction_posting, schema.journal_entry
    k, x = schema.transaction_link, schema.source_line
    entry_id = ctx.connection.execute(
        select(e.c.id)
        .join(g, (g.c.journal_entry_id == e.c.id) & g.c.released_at.is_(None))
        .join(k, (k.c.transaction_id == g.c.transaction_id) & k.c.unlinked_at.is_(None))
        .join(x, x.c.id == k.c.source_line_id)
        .where(x.c.counterparty_norm.in_(names), x.c.direction == base.direction)
        .order_by(e.c.posted_at.desc(), e.c.id.desc())
        .limit(1)
    ).scalar()
    if entry_id is None:
        return []
    entry = journal.get_entry(ctx, entry_id)
    side = "CREDIT" if base.direction == "IN" else "DEBIT"
    line = next((n for n in entry.lines if n.side == side), None)
    active = {a.code for a in masters.list_accounts(ctx).items if a.is_active}
    if line is None or line.account_code not in active:
        return []
    return [
        Suggestion(
            reason="HISTORY",
            title=line.account_name,
            reason_detail=f"{entry.entry_date} の仕訳 {entry.entry_no} と同じ相手",
            description=entry.description,
            partner_id=line.partner_id,
            lines=_lines(
                ctx, transaction, line.account_code, line.partner_id, line.tax_category_code
            ),
        )
    ]


# 自動の確定


def auto_post(ctx: Context, transaction_id: str) -> bool:
    """条件をすべて満たす取引だけを確定する。確定したら True。"""
    transaction = transactions.get(ctx, transaction_id)
    base = transaction.ledger_lines[0]
    # 返金は、元の支払いを確かめて仕訳する。店名のルールで、もう一度経費や売上にしない
    if not _names(transaction) or base.kind_code == "CORRECTION" or transaction.is_card_refund:
        return False
    rules = [r for r in matching_rules(ctx, transaction) if r.auto_post]
    if len(rules) != 1:
        return False
    y = schema.fiscal_year
    year = ctx.connection.execute(select(y).where(y.c.year == base.line_date.year)).one_or_none()
    if (
        year is None
        or year.state != "OPEN"
        or base.line_date.isoformat() < year.book_start_date
        or transactions.existing_entry_ids(ctx, transaction)
        or _transfers(ctx, transaction)
        or _payables(ctx, transaction)
        or settlements.candidates(ctx, transaction).candidates
        or settlements.has_open_invoice(ctx, transaction)
    ):
        return False
    rule = rules[0]
    accounts = {a.code for a in masters.list_accounts(ctx).items if a.is_active}
    if rule.account_code not in accounts:
        return False
    # 年分の設定などで仕訳を作れない取引は、未仕訳のまま残す
    savepoint = ctx.connection.begin_nested()
    try:
        entry_id = _post_by_rule(ctx, transaction, rule)
    except Problem:
        savepoint.rollback()
        return False
    savepoint.commit()
    transactions.attach(ctx, transaction_id, entry_id, created=True)
    return True


def _post_by_rule(
    ctx: Context, transaction: transactions.Transaction, rule: masters.PostingRule
) -> str:
    lines = _lines(ctx, transaction, rule.account_code, rule.partner_id, rule.tax_category_code)
    return journal.post(
        Context(ctx.connection, f"rule:{rule.id}"),
        journal.EntryContent(
            entry_date=transaction.line_date,
            description=rule.description or transaction.counterparty or rule.name,
            lines=[journal.LineInput(**x.model_dump()) for x in lines],
        ),
        kind="NORMAL",
    )
