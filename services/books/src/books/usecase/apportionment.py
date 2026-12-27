"""家事按分。割合の登録と、年末の按分の計算。"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, Literal, Self

from arithmetic import Ratio, Rounding, multiply
from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.columns import OPEN_END
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import select
from taxrules import TransactionDate, codes

from books.store import schema, tax
from books.usecase import adjustments, masters
from books.usecase.context import Context
from books.usecase.years import get_year

Timing = Literal["ENTRY", "YEAR_END"]
KIND: Literal["APPORTIONMENT"] = "APPORTIONMENT"


class ApportionmentRuleInput(Input):
    account_code: str
    # 空なら、科目のすべての支払いに当てはめる
    partner_id: str | None = None
    # 事業で使う割合
    business_num: int = Field(ge=0, le=1_000_000)
    business_den: int = Field(gt=0, le=1_000_000)
    timing: Timing
    basis_note: str = Field(min_length=1, max_length=400)
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.business_num > self.business_den:
            raise ValueError("事業で使う割合は、100% までにしてください")
        if self.valid_from > self.valid_to:
            raise ValueError("適用期間の終わりが、始まりより前です")
        return self


class ApportionmentRulePatch(Input):
    business_num: int | None = Field(default=None, ge=0, le=1_000_000)
    business_den: int | None = Field(default=None, gt=0, le=1_000_000)
    timing: Timing | None = None
    basis_note: str | None = Field(default=None, min_length=1, max_length=400)
    valid_from: date | None = Field(default=None, strict=False)
    valid_to: date | None = Field(default=None, strict=False)


class ApportionmentRule(ApportionmentRuleInput):
    id: str
    account_name: str
    partner_name: str | None


class ApportionmentRuleList(Output):
    items: list[ApportionmentRule]


def list_rules(ctx: Context) -> ApportionmentRuleList:
    t, a, p = schema.apportionment_rule, schema.account, schema.partner
    rows = ctx.connection.execute(
        select(t, a.c.name.label("account_name"), p.c.name.label("partner_name"))
        .join(a, a.c.code == t.c.account_code)
        .outerjoin(p, p.c.id == t.c.partner_id)
        .order_by(a.c.sort_order, p.c.name, t.c.valid_from)
    )
    return ApportionmentRuleList(
        items=[
            ApportionmentRule.model_validate(
                {n: r._mapping[n] for n in ApportionmentRule.model_fields}
            )
            for r in rows
        ]
    )


def create_rule(ctx: Context, data: ApportionmentRuleInput) -> ApportionmentRule:
    account = masters.check_account_code(ctx, data.account_code, "/account_code")
    if account.category != "EXPENSE" or account.system_role == "DEPRECIATION":
        raise unprocessable(
            "invalid_apportionment_rule",
            "按分できない科目です",
            [("/account_code", "減価償却費のほかの、経費の科目を選んでください")],
        )
    p = schema.partner
    if (
        data.partner_id
        and not ctx.connection.execute(select(p.c.id).where(p.c.id == data.partner_id)).first()
    ):
        raise unprocessable(
            "unknown_partner",
            "登録していない取引先です",
            [("/partner_id", "取引先を選んでください")],
        )
    _check(ctx, data, None)
    rule_id = new_id()
    ctx.connection.execute(
        schema.apportionment_rule.insert().values(id=rule_id, **data.model_dump(mode="json"))
    )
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
    t = schema.apportionment_rule
    after = data.model_dump(mode="json")
    ctx.connection.execute(t.update().where(t.c.id == rule_id).values(**after))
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
    y = schema.fiscal_year
    closed = ctx.connection.execute(
        select(y.c.year).where(y.c.state == "CLOSED").order_by(y.c.year.desc()).limit(1)
    ).scalar()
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


def business_part(amount: int, ratio: Ratio) -> int:
    """事業の分。経費を多く見積もらないように、端数を切り捨てる。"""
    return multiply(amount, ratio, Rounding.FLOOR)


# 年末の按分


def _gross(row: Any) -> int:
    """借方を正とした、税込の額。"""
    amount: int = row.gross_amount
    return amount if row.side == "DEBIT" else -amount


_CREDITS = {"QUALIFIED": "インボイスあり", "LEDGER_ONLY": "帳簿だけ", "NONE": "控除なし"}


def _tax_note(ctx: Context, row: Any, categories: dict[str, str]) -> str:
    notes = [categories.get(row.tax_category_code, "")]
    if row.invoice_status == "TRANSITIONAL" and row.tax_date:
        day = TransactionDate(date.fromisoformat(row.tax_date))
        ratio = tax.DatabaseRules(ctx.connection).find(codes.TRANSITIONAL_CREDIT_RATIO, day).ratio()
        notes.append(f"経過措置 {ratio.num * 100 // ratio.den}%")
    elif row.invoice_status:
        notes.append(_CREDITS[row.invoice_status])
    return "、".join(x for x in notes if x)


def plan(ctx: Context, year: int) -> adjustments.AdjustmentPlan:
    settings = get_year(ctx, year).settings
    rules = list_rules(ctx).items
    x, a, e = schema.posted_line, schema.account, schema.journal_entry
    undone = e.alias()
    groups: dict[tuple[Any, ...], list[Any]] = defaultdict(list)
    rows = ctx.connection.execute(
        select(x)
        .join(a, a.c.code == x.c.account_code)
        .join(e, e.c.id == x.c.entry_id)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(
            x.c.year == year,
            a.c.category == "EXPENSE",
            # 打ち消した仕訳と反対仕訳は、合計で 0 円になる
            x.c.kind != "REVERSAL",
            undone.c.id.is_(None),
            # 計算から作った仕訳は、もう一度按分しない
            e.c.adjustment_type.is_(None),
        )
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    )
    for row in rows:
        day = date.fromisoformat(row.entry_date)
        rule = find(rules, "YEAR_END", row.account_code, row.partner_id, day)
        if rule is None:
            continue
        tax_day = date.fromisoformat(row.tax_date) if row.tax_date else None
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
        groups[key].append((rule, row, tax_day))

    lines: dict[date, list[adjustments.PlannedLine]] = defaultdict(list)
    private: dict[date, int] = defaultdict(int)
    shares: list[adjustments.PrivateShare] = []
    t = schema.tax_category
    categories = {r.code: r.name for r in ctx.connection.execute(select(t.c.code, t.c.name))}
    for key in sorted(groups):
        members = groups[key]
        rule = members[0][0]
        # 税抜経理でも、消費税を含む額を分ける。登録するときに、もう一度分けられる
        total = sum(_gross(row) for _, row, _ in members)
        # 返品などで支払いより戻りが多いまとまりでは、向きを逆にする
        part = abs(total) - business_part(abs(total), Ratio(rule.business_num, rule.business_den))
        if part == 0:
            continue
        day = date(year, 12, 31)
        if key[5] and settings.taxable_from:
            day = settings.taxable_from - timedelta(days=1)
        row = members[-1][1]
        tax_days = [d for _, _, d in members if d]
        lines[day].append(
            adjustments.PlannedLine(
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
            adjustments.PrivateShare(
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
    owner_draw = masters.role_account(ctx, "OWNER_DRAW").code
    entries = []
    for day, found in sorted(lines.items()):
        amount = private[day]
        if amount:
            found.append(
                adjustments.PlannedLine(
                    side="DEBIT" if amount > 0 else "CREDIT",
                    account_code=owner_draw,
                    amount=abs(amount),
                )
            )
        found.sort(key=lambda line: line.side == "CREDIT")
        entries.append(
            adjustments.PlannedEntry(
                key=day.isoformat(), entry_date=day, description="家事按分", lines=found
            )
        )
    return adjustments.plan(ctx, year, KIND, entries).model_copy(update={"shares": shares})


def apply(ctx: Context, year: int, data: adjustments.ApplyInput) -> adjustments.AdjustmentPlan:
    planned = plan(ctx, year)
    adjustments.check_hash(planned, data)
    adjustments.apply(ctx, planned, KIND)
    return plan(ctx, year)
