"""同じ相手の未仕訳の取引を、まとめて仕訳する。"""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date

from service_platform.problems import Problem, conflict, unprocessable

from books.domain.names import normalize_or_none
from books.domain.statement import Direction
from books.types.accounts import Account
from books.types.bulk_posting import (
    MAX_TRANSACTIONS,
    BulkEntry,
    BulkLine,
    BulkPostingInput,
    BulkPostingResult,
    GroupBy,
    GroupDetail,
    GroupedTransaction,
    GroupTemplate,
    TransactionGroup,
    TransactionGroupList,
)
from books.types.journal import EntryContent, EntryRef, LineInput
from books.types.posting_rules import PostingRule, PostingRuleInput
from books.types.screening import Obstacle
from books.types.transactions import Transaction, TransactionQuery
from books.usecase import (
    accounts,
    apportionment,
    asset_candidates,
    journal,
    posting_rules,
    screening,
    settlements,
    suggestions,
    transactions,
)
from books.usecase.context import Context
from books.usecase.withholding import guess_withholding

# 参照


def _key(transaction: Transaction) -> tuple[GroupBy, str] | None:
    """まとめる単位。違う内容の取引が混ざらないように、摘要は全く同じものだけをまとめる。"""
    if name := normalize_or_none(transaction.counterparty):
        return "NAME", name
    if transaction.counterparty is None and transaction.description:
        return "DESCRIPTION", transaction.description
    return None


def _title(transaction: Transaction) -> str:
    return transaction.counterparty or transaction.description or ""


def list_groups(ctx: Context, date_from: date | None, date_to: date | None) -> TransactionGroupList:
    groups: dict[tuple[tuple[GroupBy, str], Direction], list[Transaction]] = defaultdict(list)
    unnamed = 0
    for t in transactions.search_all(ctx, _query(date_from, date_to)):
        if key := _key(t):
            groups[key, t.direction].append(t)
        else:
            unnamed += 1
    items = [
        TransactionGroup(
            by=by,
            name=name,
            title=_title(found[-1]),
            direction=direction,
            count=len(found),
            total_amount=sum(t.amount for t in found),
            first_date=found[0].line_date,
            last_date=found[-1].line_date,
        )
        for ((by, name), direction), found in groups.items()
    ]
    items.sort(key=lambda g: (-g.count, -g.total_amount, g.by, g.name, g.direction))
    return TransactionGroupList(items=items, unnamed_count=unnamed)


def _query(
    date_from: date | None, date_to: date | None, direction: Direction | None = None
) -> TransactionQuery:
    return TransactionQuery(
        status="unposted", direction=direction, date_from=date_from, date_to=date_to
    )


def get_group(
    ctx: Context,
    by: GroupBy,
    name: str,
    direction: Direction,
    date_from: date | None,
    date_to: date | None,
) -> GroupDetail:
    unposted = transactions.search_all(ctx, _query(date_from, date_to, direction))
    found = [t for t in unposted if _key(t) == (by, name)]
    facts = screening.read_facts(ctx)
    shown = found[:MAX_TRANSACTIONS]
    obstacles = screening.find_obstacles(ctx, facts, shown)
    items = [_grouped(ctx, t, obstacles.get(t.id)) for t in shown]
    if not found:
        return GroupDetail(items=[], total=0, template=None, partner_id=None)
    partners = settlements.partners_of(facts.book, found[-1])
    return GroupDetail(
        items=items,
        total=len(found),
        template=_template(ctx, facts.book, found[-1]),
        partner_id=next(iter(partners)) if len(partners) == 1 else None,
    )


def _grouped(ctx: Context, t: Transaction, obstacle: Obstacle | None) -> GroupedTransaction:
    return GroupedTransaction(
        id=t.id,
        line_date=t.line_date,
        amount=t.amount,
        description=t.description,
        source_name=t.ledger_lines[0].source_name,
        obstacle=obstacle,
        withholding=guess_withholding(ctx, t),
    )


def _template(
    ctx: Context, book: settlements.Book, transaction: Transaction
) -> GroupTemplate | None:
    """仕訳ルール、取引先の既定の科目、同じ相手か摘要の過去の仕訳、摘要の言葉から決めた内容。"""
    side = journal.OPPOSITE["DEBIT" if transaction.direction == "IN" else "CREDIT"]
    for found in (
        *suggestions.by_rule(ctx, transaction),
        *suggestions.by_partner(ctx, book, transaction),
        *suggestions.by_history(ctx, transaction),
        *suggestions.by_wording(ctx, transaction),
    ):
        line = next((x for x in found.lines if x.side == side), None)
        if line:
            return GroupTemplate(
                reason_detail=found.reason_detail,
                account_code=line.account_code,
                partner_id=line.partner_id,
                tax_category_code=line.tax_category_code,
                description=found.description if found.reason == "RULE" else None,
            )
    return None


# 確定


def post(ctx: Context, data: BulkPostingInput) -> BulkPostingResult:
    """すべてを仕訳にする。1 件でも通らなければ、何も登録しない。"""
    found = _targets(ctx, data)
    account = accounts.check_account_code(ctx, data.account_code, "/account_code")
    _check_ratio(ctx, data, account, found)
    basis, shares = journal.read_facts(ctx), suggestions.read_shares(ctx)
    entry_ids = [_post_one(ctx, data, t, basis, shares) for t in found]
    _check_assets(ctx, data, found, entry_ids)
    rule = _create_rule(ctx, data, found[-1]) if data.rule else None
    entries = journal.load_entries(ctx, entry_ids)
    return BulkPostingResult(
        items=[
            BulkEntry(
                transaction_id=t.id,
                entry=EntryRef(id=e.id, entry_no=e.entry_no),
                entry_date=e.entry_date,
                description=e.description,
                lines=[
                    BulkLine(**x.model_dump(include=set(BulkLine.model_fields))) for x in e.lines
                ],
            )
            for t, e in zip(found, entries, strict=True)
        ],
        rule=rule,
    )


def _targets(ctx: Context, data: BulkPostingInput) -> list[Transaction]:
    """日付の順の取引。まとめて仕訳できないものがあれば、全部を示して止める。"""
    found = transactions.load(ctx, data.transaction_ids)
    if len(found) != len(data.transaction_ids):
        raise unprocessable(
            "unknown_transaction",
            "無い取引か、ほかの取引にまとめた取引が含まれています",
            [("/transaction_ids", "一覧を読み直して、選び直してください")],
        )
    groups = {(_key(t), t.direction) for t in found}
    if len(groups) != 1 or None in {key for key, _ in groups}:
        raise unprocessable(
            "mixed_transactions",
            "相手の名前か摘要と、入金か出金かが同じ取引だけを、まとめて仕訳できます",
            [("/transaction_ids", "同じ相手の取引を選んでください")],
        )
    obstacles = screening.find_obstacles(ctx, screening.read_facts(ctx), found)
    blocked = [
        {"transaction_id": t.id, **obstacles[t.id].model_dump()} for t in found if t.id in obstacles
    ]
    if blocked:
        raise conflict(
            "bulk_not_possible",
            f"まとめて仕訳できない取引が {len(blocked)} 件あります。"
            "まとめから外して、1 件ずつ仕訳してください",
            transactions=blocked,
        )
    return sorted(found, key=lambda t: (t.line_date, t.ledger_lines[0].id))


def _check_assets(
    ctx: Context,
    data: BulkPostingInput,
    found: Sequence[Transaction],
    entry_ids: Sequence[str],
) -> None:
    """固定資産かもしれない買い物があれば、確かめてもらう。"""
    candidates = {x.entry.id: x for x in asset_candidates.of_entries(ctx, entry_ids)}
    if not candidates:
        return
    if data.asset_review is None:
        raise conflict(
            asset_candidates.CODE,
            asset_candidates.TITLE,
            items=[candidates[i].model_dump(mode="json") for i in entry_ids if i in candidates],
            transactions=[
                {
                    "transaction_id": t.id,
                    "code": asset_candidates.CODE,
                    "message": asset_candidates.TITLE,
                }
                for t, i in zip(found, entry_ids, strict=True)
                if i in candidates
            ],
        )
    for entry_id in candidates:
        asset_candidates.record(ctx, entry_id, data.asset_review)


def _check_ratio(
    ctx: Context,
    data: BulkPostingInput,
    account: Account,
    found: Sequence[Transaction],
) -> None:
    if data.ratio is None:
        return
    if account.category != "EXPENSE":
        raise unprocessable(
            "ratio_not_applicable",
            "按分できない科目です",
            [("/business_num", "経費の科目だけに指定できます")],
        )
    rules = apportionment.list_rules(ctx).items
    if data.ratio.num < data.ratio.den and any(
        apportionment.find(rules, "YEAR_END", data.account_code, data.partner_id, t.line_date)
        for t in found
    ):
        raise unprocessable(
            "ratio_not_applicable",
            "年末に按分する科目です。支払いのときにも分けると、家事の分を 2 回除きます",
            [("/business_num", "この科目では、割合を指定しないでください")],
        )


def _post_one(
    ctx: Context,
    data: BulkPostingInput,
    transaction: Transaction,
    basis: journal.Facts,
    shares: suggestions.Shares,
) -> str:
    lines = suggestions.posting_lines(
        ctx,
        transaction,
        data.account_code,
        data.partner_id,
        data.tax_category_code,
        ratio=data.ratio,
        invoice_status=data.invoice_status,
        shares=shares,
    )
    with _errors_of(transaction):
        transactions.check_ledger_amounts(
            transaction, [(x.account_code, x.side, x.amount) for x in lines]
        )
        entry_id = journal.post(
            ctx,
            EntryContent(
                entry_date=transaction.line_date,
                description=data.description or _title(transaction)[:200],
                lines=[LineInput(**x.model_dump()) for x in lines],
            ),
            kind="NORMAL",
            facts=basis,
        )
    transactions.attach(ctx, transaction.id, entry_id, created=True)
    return entry_id


@contextmanager
def _errors_of(transaction: Transaction) -> Iterator[None]:
    """1 件の仕訳の誤りを、まとめの入力欄の誤りにして、どの取引かを添える。"""
    try:
        yield
    except Problem as problem:
        fields = BulkPostingInput.model_fields
        names = [(pointer.rsplit("/", 1)[-1], detail) for pointer, detail in problem.errors]
        problem.errors = list(
            dict.fromkeys(
                (f"/{name}" if name in fields else "/account_code", detail)
                for name, detail in names
            )
        )
        problem.title = (
            f"{transaction.line_date} の {transaction.amount:,} 円の取引を仕訳できません。"
            f"{problem.title}"
        )
        problem.extra["transactions"] = [
            {"transaction_id": transaction.id, "code": problem.code, "message": problem.title}
        ]
        raise


def _create_rule(ctx: Context, data: BulkPostingInput, transaction: Transaction) -> PostingRule:
    assert data.rule is not None
    if data.rule.auto_post:
        if data.ratio is not None or data.invoice_status is not None:
            raise unprocessable(
                "invalid_rule",
                "仕訳ルールには、按分の割合と控除の根拠を入れられません",
                [("/rule/auto_post", "割合と根拠を指定した相手では、自動で確定できません")],
            )
        rules = suggestions.matching_rules(suggestions.active_rules(ctx), transaction)
        others = [r for r in rules if r.auto_post]
        if others:
            raise conflict(
                "rule_overlap",
                f"この相手には、自動で確定するルール「{others[0].name}」があります。"
                "2 つに合う取引は、自動で確定しません",
            )
    name = normalize_or_none(_title(transaction))
    if name is None:
        raise unprocessable(
            "invalid_rule",
            "この摘要では、仕訳ルールを作れません",
            [("/rule", "条件に使える文字がありません")],
        )
    wanted = PostingRuleInput(
        name=_title(transaction)[:100],
        direction=transaction.direction,
        counterparty_pattern=name[:100],
        account_code=data.account_code,
        partner_id=data.partner_id,
        tax_category_code=data.tax_category_code,
        description=data.description,
        auto_post=data.rule.auto_post,
    )
    # 同じルールがあれば、増やさない。名前と順番の違いは、内容の違いとしない
    ignored = {"id", "name", "priority"}
    for rule in posting_rules.list_rules(ctx, active_only=True).items:
        if rule.model_dump(exclude=ignored) == wanted.model_dump(exclude=ignored):
            return rule
    return posting_rules.create_rule(ctx, wanted)
