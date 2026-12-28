"""仕訳ルールの登録と変更。"""

from typing import Any

from service_platform.ids import new_id
from service_platform.problems import not_found, unprocessable

from books.domain.names import normalize
from books.store import partners
from books.store import posting_rules as store
from books.types.posting_rules import (
    PostingRule,
    PostingRuleInput,
    PostingRuleList,
    PostingRulePatch,
)
from books.usecase.accounts import check_account_code, check_tax_category
from books.usecase.context import Context


def list_rules(ctx: Context, *, active_only: bool = False) -> PostingRuleList:
    return PostingRuleList(items=store.registered(ctx.connection, active_only=active_only))


def _find_rule(ctx: Context, rule_id: str) -> PostingRule:
    for item in list_rules(ctx).items:
        if item.id == rule_id:
            return item
    raise not_found("仕訳ルール")


def create_rule(ctx: Context, data: PostingRuleInput) -> PostingRule:
    rule_id = new_id()
    values = _rule_values(ctx, data)
    store.insert(ctx.connection, rule_id, values)
    ctx.audit("posting_rule", rule_id, "CREATE", None, values)
    return _find_rule(ctx, rule_id)


def update_rule(ctx: Context, rule_id: str, patch: PostingRulePatch) -> PostingRule:
    before = _find_rule(ctx, rule_id).model_dump(exclude={"id"})
    merged = {**before, **patch.model_dump(exclude_unset=True)}
    for name in ("name", "account_code", "auto_post", "is_active", "priority"):
        if merged[name] is None:
            raise unprocessable("invalid_rule", "空にできない項目です", [(f"/{name}", "必須です")])
    if (
        merged["min_amount"]
        and merged["max_amount"]
        and merged["min_amount"] > merged["max_amount"]
    ):
        raise unprocessable(
            "invalid_rule",
            "金額の範囲が正しくありません",
            [("/min_amount", "上限以下にしてください")],
        )
    values = _rule_values(ctx, PostingRuleInput.model_validate(merged))
    store.update(ctx.connection, rule_id, values)
    ctx.audit("posting_rule", rule_id, "UPDATE", before, values)
    return _find_rule(ctx, rule_id)


def _rule_values(ctx: Context, rule: PostingRuleInput) -> dict[str, Any]:
    account = check_account_code(ctx, rule.account_code, "/account_code")
    if (
        account.category in ("REVENUE", "EXPENSE")
        and not account.default_tax_category
        and not rule.tax_category_code
    ):
        raise unprocessable(
            "tax_category_required",
            "この科目は、内容によって税区分が変わります。税区分を選んでください",
            [("/tax_category_code", "必須です")],
        )
    if rule.tax_category_code:
        check_tax_category(ctx, rule.tax_category_code, "/tax_category_code")
    c = ctx.connection
    for is_known, pointer in (
        (not rule.partner_id or bool(partners.known_ids(c, [rule.partner_id])), "/partner_id"),
        (not rule.source_id or store.is_source_registered(c, rule.source_id), "/source_id"),
    ):
        if not is_known:
            raise unprocessable(
                "invalid_rule", "登録していない相手です", [(pointer, "選び直してください")]
            )
    pattern = None
    if rule.counterparty_pattern:
        pattern = normalize(rule.counterparty_pattern)
        if not pattern:
            raise unprocessable(
                "invalid_rule",
                "相手の名前が正しくありません",
                [("/counterparty_pattern", "文字がありません")],
            )
    if rule.auto_post and pattern is None:
        raise unprocessable(
            "invalid_rule",
            "自動で確定するルールには、相手の名前が要ります",
            [("/counterparty_pattern", "必須です")],
        )
    values = rule.model_dump()
    values |= {
        "counterparty_pattern": pattern,
        "auto_post": int(rule.auto_post),
        "is_active": int(rule.is_active),
    }
    return values
