"""仕訳の候補と、自動の確定。"""

from datetime import date
from typing import Literal

from arithmetic import Ratio
from service_platform.api import Output
from service_platform.problems import Problem
from sqlalchemy import ColumnElement, func, select

from books.domain.names import normalize_or_none
from books.store import schema
from books.types.journal import EntryContent, InvoiceStatus, JournalEntry, LineInput, Side
from books.types.liabilities import OpenLiability
from books.types.posting_rules import PostingRule
from books.usecase import (
    accounts,
    apportionment,
    asset_candidates,
    documents,
    journal,
    posting_rules,
    screening,
    settlements,
    transactions,
)
from books.usecase.context import Context
from books.usecase.withholding import WithholdingGuess, guess_withholding

Reason = Literal[
    "REFUND", "TRANSFER", "SETTLEMENT", "PAYMENT", "RULE", "DOCUMENT", "HISTORY", "WORDING"
]
OUT_DOCUMENTS = ("RECEIPT", "INVOICE_RECEIVED")
IN_DOCUMENTS = ("INVOICE_ISSUED",)
REFUND_DAYS = 180
REFUND_CANDIDATES = 5


class SuggestedLine(Output):
    side: Side
    account_code: str
    amount: int
    partner_id: str | None = None
    tax_category_code: str | None = None
    settles_line_id: str | None = None
    tax_date: date | None = None
    invoice_status: InvoiceStatus | None = None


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
    existing_entry_candidates: list[JournalEntry]
    suggestions: list[Suggestion]
    # 源泉徴収された後の報酬の額になりうるとき、もとの請求の額
    withholding: WithholdingGuess | None = None


def suggest(ctx: Context, transaction_id: str) -> SuggestionList:
    transaction = transactions.get(ctx, transaction_id)
    if transaction.entry:
        return SuggestionList(existing_entry_candidates=[], suggestions=[], payable_entry_ids=[])
    existing = transactions.existing_entry_ids(ctx, transaction)
    payables = screening.payables(screening.read_facts(ctx), transaction)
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
            *by_rule(ctx, transaction),
            *_documents(ctx, transaction),
            *by_history(ctx, transaction),
            *by_wording(ctx, transaction),
        ],
        withholding=guess_withholding(ctx, transaction),
    )


def posting_lines(
    ctx: Context,
    transaction: transactions.Transaction,
    account_code: str,
    partner_id: str | None = None,
    tax_category_code: str | None = None,
    *,
    ratio: Ratio | None = None,
    invoice_status: InvoiceStatus | None = None,
) -> list[SuggestedLine]:
    """口座の行と、相手の科目の仕訳。支払いのときに按分する科目では、家事の分を分ける。

    ratio は事業の割合で、省くと、登録してある割合を使う。
    """
    base = transaction.ledger_lines[0]
    side: Side = "CREDIT" if base.direction == "IN" else "DEBIT"
    if ratio is None:
        rule = apportionment.find(
            apportionment.list_rules(ctx).items, "ENTRY", account_code, partner_id, base.line_date
        )
        ratio = Ratio(rule.business_num, rule.business_den) if rule else Ratio(1, 1)
    business = apportionment.business_part(base.amount, ratio)
    others = [
        SuggestedLine(
            side=side,
            account_code=account_code,
            amount=business,
            partner_id=partner_id,
            tax_category_code=tax_category_code,
            invoice_status=invoice_status,
        ),
        SuggestedLine(
            side=side,
            account_code=accounts.role_account(ctx, "OWNER_DRAW").code,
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
    return [
        Suggestion(
            reason="TRANSFER",
            title=f"{other.ledger_lines[0].source_name}との間の移動",
            reason_detail=f"{other.line_date} に、逆向きで同じ額の取引がある",
            other_transaction_id=other.id,
        )
        for other in transactions.load(ctx, screening.transfer_ids(ctx, transaction))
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


def _payment(
    ctx: Context, transaction: transactions.Transaction, payable: OpenLiability
) -> Suggestion:
    lines = posting_lines(ctx, transaction, payable.account_code, payable.partner_id)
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


def names_of(transaction: transactions.Transaction) -> list[str]:
    """照合に使う、正規化した相手の名前と摘要。"""
    raw = [n for x in transaction.ledger_lines for n in (x.counterparty, x.description)]
    raw += [n for d in transaction.detail_lines for n in (d.counterparty, d.description)]
    return [n for n in map(normalize_or_none, raw) if n]


def matching_rules(ctx: Context, transaction: transactions.Transaction) -> list[PostingRule]:
    base = transaction.ledger_lines[0]
    names = names_of(transaction)
    return [
        r
        for r in posting_rules.list_rules(ctx, active_only=True).items
        if (r.source_id is None or r.source_id == base.source_id)
        and (r.direction is None or r.direction == base.direction)
        and (r.kind_code is None or r.kind_code == base.kind_code)
        and (r.min_amount is None or r.min_amount <= base.amount)
        and (r.max_amount is None or base.amount <= r.max_amount)
        and (r.counterparty_pattern is None or any(r.counterparty_pattern in n for n in names))
    ]


def by_rule(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    names = {a.code: a.name for a in accounts.list_accounts(ctx).items if a.is_active}
    return [
        Suggestion(
            reason="RULE",
            title=names[r.account_code],
            reason_detail=f"ルール「{r.name}」に一致",
            description=r.description,
            partner_id=r.partner_id,
            lines=posting_lines(
                ctx, transaction, r.account_code, r.partner_id, r.tax_category_code
            ),
        )
        for r in matching_rules(ctx, transaction)
        if r.account_code in names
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
            lines=posting_lines(ctx, transaction, r.code, r.counterparty) if r.code else [],
            document_ids=[r.id],
        )
        for r in rows
    ]


def by_history(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """同じ相手の、最後に確定した仕訳の科目。"""
    base = transaction.ledger_lines[0]
    g, e = schema.transaction_posting, schema.journal_entry
    k, x = schema.transaction_link, schema.source_line
    if transaction.counterparty:
        is_same: ColumnElement[bool] = x.c.counterparty_norm.in_(names_of(transaction))
    elif transaction.description:
        # 相手の名前が無い取引では、摘要が全く同じものだけを見る
        is_same = x.c.counterparty_norm.is_(None) & (x.c.description == transaction.description)
    else:
        return []
    entry_id = ctx.connection.execute(
        select(e.c.id)
        .join(g, (g.c.journal_entry_id == e.c.id) & g.c.released_at.is_(None))
        .join(k, (k.c.transaction_id == g.c.transaction_id) & k.c.unlinked_at.is_(None))
        .join(x, x.c.id == k.c.source_line_id)
        .where(is_same, x.c.direction == base.direction)
        .order_by(e.c.posted_at.desc(), e.c.id.desc())
        .limit(1)
    ).scalar()
    if entry_id is None:
        return []
    entry = journal.get_entry(ctx, entry_id)
    side = "CREDIT" if base.direction == "IN" else "DEBIT"
    line = next((n for n in entry.lines if n.side == side), None)
    active = {a.code for a in accounts.list_accounts(ctx).items if a.is_active}
    if line is None or line.account_code not in active:
        return []
    return [
        Suggestion(
            reason="HISTORY",
            title=line.account_name,
            reason_detail=f"{entry.entry_date} の仕訳 {entry.entry_no} と同じ"
            + ("相手" if transaction.counterparty else "摘要"),
            description=entry.description,
            partner_id=line.partner_id,
            lines=posting_lines(
                ctx, transaction, line.account_code, line.partner_id, line.tax_category_code
            ),
        )
    ]


def by_wording(ctx: Context, transaction: transactions.Transaction) -> list[Suggestion]:
    """相手の名前が無く、摘要だけで内容の分かる明細。"""
    text = transaction.description or ""
    if transaction.counterparty or transaction.is_merged:
        return []
    if transaction.direction == "IN" and text.endswith("利息"):
        code = accounts.role_account(ctx, "OWNER_CONTRIBUTION").code
        detail = "預金の利息は、税金が引かれて入金されるので、事業の売上や収入にしません"
    elif transaction.direction == "OUT" and text.endswith("振込手数料"):
        code, detail = "fees", "摘要が「振込手数料」"
    else:
        return []
    names = {a.code: a.name for a in accounts.list_accounts(ctx).items if a.is_active}
    if code not in names:
        return []
    return [
        Suggestion(
            reason="WORDING",
            title=names[code],
            reason_detail=detail,
            description=text,
            lines=posting_lines(ctx, transaction, code),
        )
    ]


# 自動の確定


def auto_post(ctx: Context, transaction_id: str) -> bool:
    """条件をすべて満たす取引だけを確定する。確定したら True。"""
    transaction = transactions.get(ctx, transaction_id)
    if not names_of(transaction):
        return False
    rules = [r for r in matching_rules(ctx, transaction) if r.auto_post]
    if len(rules) != 1:
        return False
    if screening.find_obstacle(ctx, screening.read_facts(ctx), transaction):
        return False
    rule = rules[0]
    usable = {a.code for a in accounts.list_accounts(ctx).items if a.is_active}
    if rule.account_code not in usable:
        return False
    # 年分の設定などで仕訳を作れない取引は、未仕訳のまま残す
    savepoint = ctx.connection.begin_nested()
    try:
        entry_id = _post_by_rule(ctx, transaction, rule)
    except Problem:
        savepoint.rollback()
        return False
    # 固定資産かもしれない買い物は、確かめてから仕訳にする
    if asset_candidates.of_entries(ctx, [entry_id]):
        savepoint.rollback()
        return False
    savepoint.commit()
    transactions.attach(ctx, transaction_id, entry_id, created=True)
    return True


def _post_by_rule(ctx: Context, transaction: transactions.Transaction, rule: PostingRule) -> str:
    lines = posting_lines(
        ctx, transaction, rule.account_code, rule.partner_id, rule.tax_category_code
    )
    return journal.post(
        Context(ctx.connection, f"rule:{rule.id}"),
        EntryContent(
            entry_date=transaction.line_date,
            description=rule.description or transaction.counterparty or rule.name,
            lines=[LineInput(**x.model_dump()) for x in lines],
        ),
        kind="NORMAL",
    )
