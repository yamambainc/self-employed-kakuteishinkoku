"""家事按分。割合の登録と、年末の按分の計算。"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, Literal

from arithmetic import Ratio
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from taxrules import TransactionDate, codes

from books.domain.apportionment import business_part
from books.store import accounts as stored_accounts
from books.store import apportionment as store
from books.store import partners, tax
from books.types.adjustments import (
    AdjustmentPlan,
    ApplyInput,
    PlannedEntry,
    PlannedLine,
    PrivateShare,
)
from books.types.apportionment import (
    ApplicableRule,
    ApportionedAmount,
    ApportionmentRule,
    ApportionmentRuleInput,
    ApportionmentRuleList,
    ApportionmentRulePatch,
    Timing,
)
from books.usecase import accounts, adjustments
from books.usecase.context import Context
from books.usecase.years import get_year, list_years

KIND: Literal["APPORTIONMENT"] = "APPORTIONMENT"


def list_rules(ctx: Context) -> ApportionmentRuleList:
    return ApportionmentRuleList(items=store.registered(ctx.connection))


def create_rule(ctx: Context, data: ApportionmentRuleInput) -> ApportionmentRule:
    account = accounts.check_account_code(ctx, data.account_code, "/account_code")
    if account.category != "EXPENSE" or account.system_role == "DEPRECIATION":
        raise unprocessable(
            "invalid_apportionment_rule",
            "按分できない科目です",
            [("/account_code", "減価償却費のほかの、経費の科目を選んでください")],
        )
    if data.partner_id and not partners.known_ids(ctx.connection, [data.partner_id]):
        raise unprocessable(
            "unknown_partner",
            "登録していない取引先です",
            [("/partner_id", "取引先を選んでください")],
        )
    _check(ctx, data, None)
    rule_id = new_id()
    store.insert(ctx.connection, rule_id, data)
    return _get(ctx, rule_id)


def update_rule(ctx: Context, rule_id: str, patch: ApportionmentRulePatch) -> ApportionmentRule:
    before = _get(ctx, rule_id)
    changes = {k: v for k, v in patch.model_dump().items() if v is not None}
    values = {**before.model_dump(include=set(ApportionmentRuleInput.model_fields)), **changes}
    if values["business_num"] > values["business_den"] or values["valid_from"] > values["valid_to"]:
        raise unprocessable(
            "invalid_apportionment_rule",
            "割合と適用期間を確かめてください",
            [("/business_num", "100% まで"), ("/valid_to", "始まりの日以後")],
        )
    data = ApportionmentRuleInput(**values)
    _check(ctx, data, before)
    after = data.model_dump(mode="json")
    store.update(ctx.connection, rule_id, after)
    ctx.audit(
        "apportionment_rule",
        rule_id,
        "UPDATE",
        before.model_dump(mode="json", include=set(after)),
        after,
    )
    return _get(ctx, rule_id)


def _get(ctx: Context, rule_id: str) -> ApportionmentRule:
    for rule in list_rules(ctx).items:
        if rule.id == rule_id:
            return rule
    raise not_found("按分の割合")


def _check(ctx: Context, data: ApportionmentRuleInput, before: ApportionmentRule | None) -> None:
    for other in list_rules(ctx).items:
        if (
            (before is None or other.id != before.id)
            and (other.account_code, other.partner_id) == (data.account_code, data.partner_id)
            and other.valid_from <= data.valid_to
            and data.valid_from <= other.valid_to
        ):
            raise conflict(
                "apportionment_rule_overlap",
                f"{other.valid_from} からの割合と、適用期間が重なっています。"
                "割合が変わるときは、先に今の割合の終わりの日を入れてください",
            )
    # 締めた年分で使った割合は変えない
    closed = max((y.year for y in list_years(ctx).items if y.state == "CLOSED"), default=None)
    if closed is None:
        return
    end = date(closed, 12, 31)
    same = before is not None and (
        Ratio(before.business_num, before.business_den)
        == Ratio(data.business_num, data.business_den)
        and before.timing == data.timing
        and before.valid_from == data.valid_from
        and (before.valid_to == data.valid_to or min(before.valid_to, data.valid_to) >= end)
    )
    starts = min(data.valid_from, before.valid_from) if before else data.valid_from
    if not same and starts <= end:
        raise conflict(
            "used_in_closed_year",
            f"締めた年分にかかる割合は変えられません。{closed + 1}-01-01 以後の割合として"
            "登録してください",
        )


def find(
    rules: Sequence[ApportionmentRule],
    timing: Timing,
    account_code: str,
    partner_id: str | None,
    day: date,
) -> ApportionmentRule | None:
    """取引先を指定した割合を優先する。どちらの割合も、timing が違えば使わない。"""
    found = [
        r
        for r in rules
        if r.account_code == account_code
        and r.partner_id in (None, partner_id)
        and r.valid_from <= day <= r.valid_to
    ]
    if not found:
        return None
    best = min(found, key=lambda r: r.partner_id is None)
    return best if best.timing == timing else None


def applicable(
    ctx: Context, account_code: str, partner_id: str | None, day: date
) -> ApplicableRule:
    """支払いのときに、家事の分を分ける割合。"""
    return ApplicableRule(rule=find(list_rules(ctx).items, "ENTRY", account_code, partner_id, day))


def split(ctx: Context, rule_id: str, amount: int) -> ApportionedAmount:
    rule = _get(ctx, rule_id)
    business = business_part(amount, Ratio(rule.business_num, rule.business_den))
    return ApportionedAmount(
        business_amount=business,
        private_amount=amount - business,
        private_account_code=accounts.role_account(ctx, "OWNER_DRAW").code,
    )


# 年末の按分


_CREDITS = {"QUALIFIED": "インボイスあり", "LEDGER_ONLY": "帳簿だけ", "NONE": "控除なし"}


def _tax_note(ctx: Context, line: store.ExpenseLine, categories: dict[str, str]) -> str:
    notes = [categories.get(line.tax_category_code or "", "")]
    if line.invoice_status == "TRANSITIONAL" and line.tax_date:
        day = TransactionDate(line.tax_date)
        ratio = tax.DatabaseRules(ctx.connection).find(codes.TRANSITIONAL_CREDIT_RATIO, day).ratio()
        notes.append(f"経過措置 {ratio.num * 100 // ratio.den}%")
    elif line.invoice_status:
        notes.append(_CREDITS[line.invoice_status])
    return "、".join(x for x in notes if x)


def plan(ctx: Context, year: int) -> AdjustmentPlan:
    settings = get_year(ctx, year).settings
    rules = list_rules(ctx).items
    groups: dict[tuple[Any, ...], list[tuple[ApportionmentRule, store.ExpenseLine]]] = defaultdict(
        list
    )
    for row in store.expense_lines(ctx.connection, year):
        rule = find(rules, "YEAR_END", row.account_code, row.partner_id, row.entry_date)
        if rule is None:
            continue
        tax_day = row.tax_date
        period = (
            tax.transitional_period(ctx.connection, tax_day)
            if tax_day and row.invoice_status == "TRANSITIONAL"
            else None
        )
        is_before = bool(tax_day and settings.taxable_from and tax_day < settings.taxable_from)
        key = (
            row.account_code,
            row.tax_category_code or "",
            row.tax_rule_set_id or "",
            row.invoice_status or "",
            period or "",
            is_before,
            rule.id,
        )
        groups[key].append((rule, row))

    lines: dict[date, list[PlannedLine]] = defaultdict(list)
    private: dict[date, int] = defaultdict(int)
    shares: list[PrivateShare] = []
    categories = {t.code: t.name for t in stored_accounts.tax_categories(ctx.connection)}
    for key in sorted(groups):
        members = groups[key]
        rule = members[0][0]
        # 税抜経理でも、消費税を含む額を分ける。登録するときに、もう一度分けられる
        total = sum(row.gross_amount for _, row in members)
        # 返品などで支払いより戻りが多いまとまりでは、向きを逆にする
        part = abs(total) - business_part(abs(total), Ratio(rule.business_num, rule.business_den))
        if part == 0:
            continue
        day = date(year, 12, 31)
        if key[5] and settings.taxable_from:
            day = settings.taxable_from - timedelta(days=1)
        row = members[-1][1]
        tax_days = [row.tax_date for _, row in members if row.tax_date]
        lines[day].append(
            PlannedLine(
                side="CREDIT" if total > 0 else "DEBIT",
                account_code=row.account_code,
                amount=part,
                partner_id=rule.partner_id,
                tax_category_code=row.tax_category_code,
                tax_date=max(tax_days) if tax_days else None,
                invoice_status=row.invoice_status,
            )
        )
        private[day] += part if total > 0 else -part
        shares.append(
            PrivateShare(
                account_name=rule.account_name,
                entry_date=day,
                total_amount=total,
                business_num=rule.business_num,
                business_den=rule.business_den,
                private_amount=part if total > 0 else -part,
                basis_note=rule.basis_note,
                tax_note=_tax_note(ctx, row, categories),
            )
        )
    owner_draw = accounts.role_account(ctx, "OWNER_DRAW").code
    entries = []
    for day, found in sorted(lines.items()):
        amount = private[day]
        if amount:
            found.append(
                PlannedLine(
                    side="DEBIT" if amount > 0 else "CREDIT",
                    account_code=owner_draw,
                    amount=abs(amount),
                )
            )
        found.sort(key=lambda line: line.side == "CREDIT")
        entries.append(
            PlannedEntry(key=day.isoformat(), entry_date=day, description="家事按分", lines=found)
        )
    return adjustments.plan(ctx, year, KIND, entries).model_copy(update={"shares": shares})


def apply(ctx: Context, year: int, data: ApplyInput) -> AdjustmentPlan:
    planned = plan(ctx, year)
    adjustments.check_hash(planned, data)
    adjustments.apply(ctx, planned, KIND)
    return plan(ctx, year)
