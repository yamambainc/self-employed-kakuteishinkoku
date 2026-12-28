"""仕訳の候補と、自動の確定。"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import batched

from arithmetic import Ratio
from service_platform.problems import Problem

from books.domain.apportionment import business_part
from books.domain.names import normalize_or_none
from books.domain.statement import Direction
from books.store import documents as stored_documents
from books.store import transactions as stored_transactions
from books.types.accounts import Account
from books.types.apportionment import ApportionmentRule
from books.types.journal import EntryContent, InvoiceStatus, LineInput, Side, gross_lines
from books.types.liabilities import OpenLiability
from books.types.partners import Partner
from books.types.posting_rules import PostingRule
from books.types.suggestions import SuggestedLine, Suggestion, SuggestionList
from books.types.transactions import Transaction
from books.usecase import (
    accounts,
    apportionment,
    asset_candidates,
    journal,
    liabilities,
    partners,
    posting_rules,
    screening,
    settlements,
    transactions,
)
from books.usecase.context import Context
from books.usecase.withholding import guess_withholding

OUT_DOCUMENTS = ("RECEIPT", "INVOICE_RECEIVED")
IN_DOCUMENTS = ("INVOICE_ISSUED",)
REFUND_DAYS = 180
REFUND_CANDIDATES = 5
# 1 回に読む取引の数
BATCH = 500


def suggest(ctx: Context, transaction_id: str) -> SuggestionList:
    transaction = transactions.get(ctx, transaction_id)
    if transaction.entry:
        return SuggestionList(existing_entry_candidates=[], suggestions=[], payable_entry_ids=[])
    existing = transactions.existing_entry_ids(ctx, [transaction]).get(transaction.id, [])
    facts = screening.read_facts(ctx)
    payables = screening.payables(facts, transaction)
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
            *by_partner(ctx, facts.book, transaction),
            *by_history(ctx, transaction),
            *by_wording(ctx, transaction),
        ],
        withholding=guess_withholding(ctx, transaction),
    )


@dataclass(frozen=True)
class Shares:
    """事業と家事に分けるためのデータ。たくさんの仕訳を作るときは、1 回だけ読んで使い回す。"""

    rules: Sequence[ApportionmentRule]
    owner_draw: str


def read_shares(ctx: Context) -> Shares:
    return Shares(
        apportionment.list_rules(ctx).items, accounts.role_account(ctx, "OWNER_DRAW").code
    )


def posting_lines(
    ctx: Context,
    transaction: Transaction,
    account_code: str,
    partner_id: str | None = None,
    tax_category_code: str | None = None,
    *,
    ratio: Ratio | None = None,
    invoice_status: InvoiceStatus | None = None,
    shares: Shares | None = None,
) -> list[SuggestedLine]:
    """口座の行と、相手の科目の仕訳。支払いのときに按分する科目では、家事の分を分ける。

    ratio は事業の割合で、省くと、登録してある割合を使う。
    """
    shares = shares or read_shares(ctx)
    base = transaction.ledger_lines[0]
    side: Side = "CREDIT" if base.direction == Direction.IN else "DEBIT"
    if ratio is None:
        rule = apportionment.find(shares.rules, "ENTRY", account_code, partner_id, base.line_date)
        ratio = Ratio(rule.business_num, rule.business_den) if rule else Ratio(1, 1)
    business = business_part(base.amount, ratio)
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
            account_code=shares.owner_draw,
            amount=base.amount - business,
        ),
    ]
    others = [x for x in others if x.amount]
    ledger = SuggestedLine(
        side=journal.OPPOSITE[side], account_code=base.account_code, amount=base.amount
    )
    return [*others, ledger] if side == "DEBIT" else [ledger, *others]


def _refunds(ctx: Context, transaction: Transaction) -> list[Suggestion]:
    """カードの取消や返金の、元の支払い。承認番号が同じものを先に、額と日付の近い順に並べる。"""
    if not transaction.is_card_refund:
        return []
    base = transaction.ledger_lines[0]
    name = normalize_or_none(base.counterparty)
    rows = stored_transactions.possible_originals(
        ctx.connection, base, name, within_days=REFUND_DAYS, limit=REFUND_CANDIDATES
    )
    originals = {n.id: n for n in transactions.load(ctx, [i for i, _ in rows])}
    refunded = stored_transactions.count_refunds(ctx.connection, originals, transaction.id)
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
    ctx: Context, transaction: Transaction, original: Transaction
) -> list[SuggestedLine]:
    """元の支払いの仕訳を、返金の額だけ戻す仕訳。元の支払いが未仕訳なら空。"""
    if original.entry is None:
        return []
    base = transaction.ledger_lines[0]
    entry = journal.get_entry(ctx, original.entry.id)
    paid = [n for n in gross_lines(entry) if n.side == "DEBIT"]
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


def _transfers(ctx: Context, transaction: Transaction) -> list[Suggestion]:
    return [
        Suggestion(
            reason="TRANSFER",
            title=f"{other.ledger_lines[0].source_name}との間の移動",
            reason_detail=f"{other.line_date} に、逆向きで同じ額の取引がある",
            other_transaction_id=other.id,
        )
        for other in transactions.load(
            ctx, screening.transfer_ids(ctx, [transaction]).get(transaction.id, [])
        )
    ]


def _settlements(ctx: Context, transaction: Transaction) -> list[Suggestion]:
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


def _payment(ctx: Context, transaction: Transaction, payable: OpenLiability) -> Suggestion:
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


def names_of(transaction: Transaction) -> list[str]:
    """照合に使う、正規化した相手の名前と摘要。"""
    raw = [n for x in transaction.ledger_lines for n in (x.counterparty, x.description)]
    raw += [n for d in transaction.detail_lines for n in (d.counterparty, d.description)]
    return [n for n in map(normalize_or_none, raw) if n]


def matching_rules(rules: Iterable[PostingRule], transaction: Transaction) -> list[PostingRule]:
    """rules のうち、取引に合うもの。"""
    base = transaction.ledger_lines[0]
    names = names_of(transaction)
    return [
        r
        for r in rules
        if (r.source_id is None or r.source_id == base.source_id)
        and (r.direction is None or r.direction == base.direction)
        and (r.kind_code is None or r.kind_code == base.kind_code)
        and (r.min_amount is None or r.min_amount <= base.amount)
        and (r.max_amount is None or base.amount <= r.max_amount)
        and (r.counterparty_pattern is None or any(r.counterparty_pattern in n for n in names))
    ]


def active_rules(ctx: Context) -> list[PostingRule]:
    return posting_rules.list_rules(ctx, active_only=True).items


def by_rule(ctx: Context, transaction: Transaction) -> list[Suggestion]:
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
        for r in matching_rules(active_rules(ctx), transaction)
        if r.account_code in names
    ]


def _documents(ctx: Context, transaction: Transaction) -> list[Suggestion]:
    """金額が一致し、日付が近く、まだ仕訳に結び付いていない証憑。"""
    base = transaction.ledger_lines[0]
    rows = stored_documents.unlinked_near(
        ctx.connection,
        kinds=OUT_DOCUMENTS if base.direction == Direction.OUT else IN_DOCUMENTS,
        amount=base.amount,
        day=base.line_date,
        within_days=transactions.NEAR_DAYS,
    )
    registered = {p.id: p for p in partners.list_partners(ctx).items} if rows else {}
    found = []
    for r in rows:
        partner = registered.get(r.partner_id or "")
        account = _default_account(ctx, transaction, partner) if partner else None
        found.append(
            Suggestion(
                reason="DOCUMENT",
                title=account.name if account else r.partner_name,
                reason_detail=f"{r.partner_name}の証憑「{r.file_name}」と、金額と日付が一致",
                partner_id=r.partner_id,
                lines=posting_lines(ctx, transaction, account.code, r.partner_id)
                if account
                else [],
                document_ids=[r.id],
            )
        )
    return found


def _default_account(ctx: Context, transaction: Transaction, partner: Partner) -> Account | None:
    """取引の仕訳に使える、取引先の既定の科目。"""
    if transaction.is_card_refund or transaction.is_merged or not partner.is_active:
        return None
    # 入金を経費に、出金を収益にすると、返品や値引きの仕訳になる
    opposite = "EXPENSE" if transaction.direction == Direction.IN else "REVENUE"
    return next(
        (
            a
            for a in accounts.list_accounts(ctx).items
            if a.code == partner.default_account_code
            and a.is_active
            and a.category != opposite
            and a.code != transaction.ledger_lines[0].account_code
        ),
        None,
    )


def matching_partner(
    ctx: Context, book: settlements.Book, transaction: Transaction
) -> Partner | None:
    """相手の名前が合う取引先。使わない取引先は数えず、2 つ以上に合うときは決めない。"""
    matched = settlements.partners_of(book, transaction)
    found = [p for p in partners.list_partners(ctx).items if p.id in matched and p.is_active]
    return found[0] if len(found) == 1 else None


def by_partner(ctx: Context, book: settlements.Book, transaction: Transaction) -> list[Suggestion]:
    """相手の名前が合う取引先の、既定の科目。"""
    partner = matching_partner(ctx, book, transaction)
    account = _default_account(ctx, transaction, partner) if partner else None
    if partner is None or account is None:
        return []
    return [
        Suggestion(
            reason="PARTNER",
            title=account.name,
            reason_detail=f"取引先「{partner.name}」の既定の科目",
            partner_id=partner.id,
            lines=posting_lines(ctx, transaction, account.code, partner.id),
        )
    ]


def by_history(ctx: Context, transaction: Transaction) -> list[Suggestion]:
    """同じ相手の、最後に確定した仕訳の科目。"""
    base = transaction.ledger_lines[0]
    if transaction.counterparty:
        names = names_of(transaction)
        if not names:
            return []
        entry_id = stored_transactions.last_entry_id(ctx.connection, base.direction, names=names)
    elif transaction.description:
        # 相手の名前が無い取引では、摘要が全く同じものだけを見る
        entry_id = stored_transactions.last_entry_id(
            ctx.connection, base.direction, description=transaction.description
        )
    else:
        return []
    if entry_id is None:
        return []
    entry = journal.get_entry(ctx, entry_id)
    side = "CREDIT" if base.direction == Direction.IN else "DEBIT"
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


def by_wording(ctx: Context, transaction: Transaction) -> list[Suggestion]:
    """相手の名前が無く、摘要だけで内容の分かる明細。"""
    text = transaction.description or ""
    if transaction.counterparty or transaction.is_merged:
        return []
    if transaction.direction == Direction.IN and text.endswith("利息"):
        code = accounts.role_account(ctx, "OWNER_CONTRIBUTION").code
        detail = "預金の利息は、税金が引かれて入金されるので、事業の売上や収入にしません"
    elif transaction.direction == Direction.OUT and text.endswith("振込手数料"):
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


def auto_post(ctx: Context, transaction_ids: Sequence[str]) -> int:
    """同じ口座の取引のうち、条件をすべて満たすものだけを確定する。確定した数を返す。"""
    usable = {a.code for a in accounts.list_accounts(ctx).items if a.is_active}
    rules = [r for r in active_rules(ctx) if r.auto_post]
    if not rules:
        return 0
    count = 0
    for ids in batched(transaction_ids, BATCH, strict=False):
        chosen = [
            (t, matched[0])
            for t in transactions.load(ctx, ids)
            if names_of(t) and len(matched := matching_rules(rules, t)) == 1
        ]
        count += _auto_post(ctx, [(t, r) for t, r in chosen if r.account_code in usable])
    return count


def _auto_post(ctx: Context, chosen: Sequence[tuple[Transaction, PostingRule]]) -> int:
    if not chosen:
        return 0
    facts, basis, shares = screening.read_facts(ctx), journal.read_facts(ctx), read_shares(ctx)
    obstacles = screening.find_obstacles(ctx, facts, [t for t, _ in chosen])
    count = 0
    for transaction, rule in chosen:
        # 同じ口座の取引から作る仕訳は、ほかの取引の重複にも、移動の相手にもならない。
        # 未払金だけは、ここで計上したものが、後の取引の支払いの相手になる
        if transaction.id in obstacles or screening.payables(facts, transaction):
            continue
        if not _auto_post_one(ctx, transaction, rule, basis, shares):
            continue
        count += 1
        if basis.accounts[rule.account_code].category == "LIABILITY":
            facts = replace(facts, liabilities=liabilities.open_liabilities(ctx))
    return count


def _auto_post_one(
    ctx: Context, transaction: Transaction, rule: PostingRule, basis: journal.Facts, shares: Shares
) -> bool:
    # 年分の設定などで仕訳を作れない取引は、未仕訳のまま残す
    savepoint = ctx.connection.begin_nested()
    try:
        entry_id = _post_by_rule(ctx, transaction, rule, basis, shares)
    except Problem:
        savepoint.rollback()
        return False
    # 固定資産かもしれない買い物は、確かめてから仕訳にする
    if asset_candidates.of_entries(ctx, [entry_id]):
        savepoint.rollback()
        return False
    savepoint.commit()
    transactions.attach(ctx, transaction.id, entry_id, created=True)
    return True


def _post_by_rule(
    ctx: Context, transaction: Transaction, rule: PostingRule, basis: journal.Facts, shares: Shares
) -> str:
    lines = posting_lines(
        ctx,
        transaction,
        rule.account_code,
        rule.partner_id,
        rule.tax_category_code,
        shares=shares,
    )
    return journal.post(
        ctx.acting_as(f"rule:{rule.id}"),
        EntryContent(
            entry_date=transaction.line_date,
            description=rule.description or transaction.counterparty or rule.name,
            lines=[LineInput(**x.model_dump()) for x in lines],
        ),
        kind="NORMAL",
        facts=basis,
    )
