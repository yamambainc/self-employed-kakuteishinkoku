"""勘定科目、税区分、取引先、仕訳ルールの登録と変更。"""

from collections import defaultdict
from datetime import date
from itertools import pairwise
from typing import Annotated, Any, Literal, Self

from closing_contract import REPORT_LINES, Category
from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.columns import OPEN_END
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, text_pattern, unprocessable
from sqlalchemy import Row, func, select

from books.domain.chart import ACCOUNTS, HINTS, TAX_CATEGORIES
from books.domain.names import normalize
from books.domain.statement import Direction, KindCode
from books.store import schema
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT, CorporateNumber, RegistrationNo


def load_initial_chart(ctx: Context) -> None:
    """足りない科目と税区分だけを登録する。利用者が変えた名前は書き換えない。"""
    c = ctx.connection
    known = set(c.execute(select(schema.tax_category.c.code)).scalars())
    for i, t in enumerate(TAX_CATEGORIES):
        if t.code not in known:
            c.execute(schema.tax_category.insert().values(**t._asdict(), sort_order=i))
    known = set(c.execute(select(schema.account.c.code)).scalars())
    names = set(c.execute(select(schema.account.c.name)).scalars())
    for i, a in enumerate(ACCOUNTS):
        if a.code not in known:
            # 後の版で足した科目と同じ名前を、利用者が先に使っていることがある
            name = f"{a.name}（初期の科目）" if a.name in names else a.name
            values = {**a._asdict(), "name": name}
            c.execute(
                schema.account.insert().values(
                    **values, category=a.category, is_active=1, sort_order=(i + 1) * 10
                )
            )


# 勘定科目


class Account(Output):
    code: str
    name: str
    category: Category
    report_line: str
    report_line_name: str
    default_tax_category: str | None
    system_role: str | None
    is_active: bool
    # 科目を選ぶ画面に出す説明。利用者が足した科目では空
    example: str | None
    is_common: bool
    tax_note: str | None


class AccountList(Output):
    items: list[Account]


class AccountInput(Input):
    code: Annotated[
        str,
        text_pattern(
            r"^[a-z][a-z0-9_]{0,39}$",
            "英小文字で始め、英小文字、数字、下線で入力してください",
        ),
    ]
    name: str = Field(min_length=1, max_length=40)
    report_line: str
    default_tax_category: str | None = None


class AccountPatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    report_line: str | None = None
    default_tax_category: str | None = None
    is_active: bool | None = None


class ReportLine(Output):
    code: str
    name: str
    category: Category


class ReportLineList(Output):
    items: list[ReportLine]


class TaxCategory(Output):
    code: str
    name: str
    side: str
    treatment: str
    rate_kind: str | None


class TaxCategoryList(Output):
    items: list[TaxCategory]


def list_report_lines() -> ReportLineList:
    return ReportLineList(
        items=[
            ReportLine(code=k, name=x.name, category=x.category) for k, x in REPORT_LINES.items()
        ]
    )


def list_tax_categories(ctx: Context) -> TaxCategoryList:
    t = schema.tax_category
    rows = ctx.connection.execute(select(t).order_by(t.c.sort_order))
    return TaxCategoryList(
        items=[
            TaxCategory.model_validate({n: r._mapping[n] for n in TaxCategory.model_fields})
            for r in rows
        ]
    )


def list_accounts(ctx: Context) -> AccountList:
    t = schema.account
    rows = ctx.connection.execute(select(t).order_by(t.c.sort_order, t.c.code))
    return AccountList(items=[_account(r) for r in rows])


def _account(row: Row[Any]) -> Account:
    hint = HINTS.get(row.code)
    return Account(
        code=row.code,
        name=row.name,
        category=row.category,
        report_line=row.report_line,
        report_line_name=REPORT_LINES[row.report_line].name,
        default_tax_category=row.default_tax_category,
        system_role=row.system_role,
        is_active=bool(row.is_active),
        example=hint.example if hint else None,
        is_common=hint is not None and hint.is_common,
        tax_note=hint.tax_note if hint else None,
    )


def _find_account(ctx: Context, code: str) -> Account:
    t = schema.account
    row = ctx.connection.execute(select(t).where(t.c.code == code)).one_or_none()
    if row is None:
        raise not_found("勘定科目")
    return _account(row)


def create_account(ctx: Context, data: AccountInput) -> Account:
    t = schema.account
    if ctx.connection.execute(select(t.c.code).where(t.c.code == data.code)).first():
        raise conflict("account_exists", "同じ科目が登録されています")
    _check_account_name(ctx, data.name, None)
    category = _check_account(ctx, data.report_line, data.default_tax_category)
    last = select(func.max(t.c.sort_order)).where(t.c.category == category)
    values = {
        **data.model_dump(),
        "category": category,
        "is_active": 1,
        "sort_order": (ctx.connection.execute(last).scalar() or 0) + 1,
    }
    ctx.connection.execute(t.insert().values(**values))
    ctx.audit("account", data.code, "CREATE", None, values)
    return _find_account(ctx, data.code)


def update_account(ctx: Context, code: str, patch: AccountPatch) -> Account:
    before = _find_account(ctx, code)
    values = patch.model_dump(exclude_unset=True)
    if "name" in values:
        _check_account_name(ctx, values["name"], code)
    if before.system_role and values.get("is_active") is False:
        raise conflict("account_in_use", "仕訳を自動で作る処理が使う科目は、無効にできません")
    category = _check_account(
        ctx,
        values.get("report_line") or before.report_line,
        values.get("default_tax_category", before.default_tax_category),
    )
    if category != before.category:
        raise unprocessable(
            "category_mismatch",
            "資産、負債、資本、収益、費用の区分は変えられません",
            [("/report_line", "同じ区分の行を選んでください")],
        )
    for name in ("name", "report_line", "is_active"):
        if name in values and values[name] is None:
            raise unprocessable(
                "invalid_account", "空にできない項目です", [(f"/{name}", "必須です")]
            )
    if values:
        t = schema.account
        if "is_active" in values:
            values["is_active"] = int(values["is_active"])
        ctx.connection.execute(t.update().where(t.c.code == code).values(**values))
        ctx.audit("account", code, "UPDATE", before.model_dump(), values)
    return _find_account(ctx, code)


def _check_account_name(ctx: Context, name: str, code: str | None) -> None:
    t = schema.account
    same = select(t.c.code).where(t.c.name == name, t.c.code.is_distinct_from(code))
    if ctx.connection.execute(same).first():
        raise conflict("account_exists", "同じ名前の科目があります")


def _check_account(ctx: Context, report_line: str, tax_category: str | None) -> Category:
    if report_line not in REPORT_LINES:
        raise unprocessable(
            "unknown_report_line",
            "決算書の行を選んでください",
            [("/report_line", "一覧に無い行です")],
        )
    if tax_category is not None:
        check_tax_category(ctx, tax_category, "/default_tax_category")
    return REPORT_LINES[report_line].category


def check_tax_category(ctx: Context, code: str, pointer: str) -> None:
    t = schema.tax_category
    if not ctx.connection.execute(select(t.c.code).where(t.c.code == code)).first():
        raise unprocessable(
            "unknown_tax_category",
            "税区分を選んでください",
            [(pointer, "登録していない税区分です")],
        )


def check_account_code(ctx: Context, code: str, pointer: str) -> Row[Any]:
    t = schema.account
    row = ctx.connection.execute(select(t).where(t.c.code == code)).one_or_none()
    if row is None or not row.is_active:
        raise unprocessable(
            "unknown_account", "科目を選んでください", [(pointer, "使えない科目です")]
        )
    return row


# 取引先


class InvoiceRegistration(Input):
    registration_no: RegistrationNo
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.valid_from > self.valid_to:
            raise ValueError("取消日は登録日以後にしてください")
        return self


class PartnerFields(Input):
    name: str = Field(min_length=1, max_length=100)
    name_kana: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    corporate_number: CorporateNumber | None = None
    default_account_code: str | None = None
    # 明細に現れる名前
    aliases: list[str] = Field(default=[], max_length=50)
    invoice_registrations: list[InvoiceRegistration] = Field(default=[], max_length=20)


class PartnerInput(PartnerFields):
    pass


class PartnerPatch(Input):
    """aliases と invoice_registrations は、送った内容で全体を置き換える。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    name_kana: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    corporate_number: CorporateNumber | None = None
    default_account_code: str | None = None
    aliases: list[str] | None = Field(default=None, max_length=50)
    invoice_registrations: list[InvoiceRegistration] | None = Field(default=None, max_length=20)
    is_active: bool | None = None


class Partner(PartnerFields):
    id: str
    is_active: bool


class PartnerList(Output):
    items: list[Partner]


def list_partners(ctx: Context) -> PartnerList:
    c = ctx.connection
    p, a, r = schema.partner, schema.partner_alias, schema.partner_invoice_registration
    aliases: dict[str, list[str]] = defaultdict(list)
    for row in c.execute(select(a).order_by(a.c.id)):
        aliases[row.partner_id].append(row.alias)
    registrations: dict[str, list[InvoiceRegistration]] = defaultdict(list)
    for row in c.execute(select(r).order_by(r.c.valid_from)):
        registrations[row.partner_id].append(
            InvoiceRegistration(
                registration_no=row.registration_no,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
            )
        )
    return PartnerList(
        items=[
            Partner(
                id=row.id,
                name=row.name,
                name_kana=row.name_kana,
                address=row.address,
                corporate_number=row.corporate_number,
                default_account_code=row.default_account_code,
                aliases=aliases[row.id],
                invoice_registrations=registrations[row.id],
                is_active=bool(row.is_active),
            )
            for row in c.execute(select(p).order_by(p.c.name))
        ]
    )


def get_partner(ctx: Context, partner_id: str) -> Partner:
    for item in list_partners(ctx).items:
        if item.id == partner_id:
            return item
    raise not_found("取引先")


def create_partner(ctx: Context, data: PartnerInput) -> Partner:
    partner_id = new_id()
    _check_partner(ctx, partner_id, data.name, data.default_account_code)
    columns = data.model_dump(exclude={"aliases", "invoice_registrations"})
    ctx.connection.execute(schema.partner.insert().values(id=partner_id, is_active=1, **columns))
    _replace_aliases(ctx, partner_id, data.aliases)
    _replace_registrations(ctx, partner_id, data.invoice_registrations)
    ctx.audit("partner", partner_id, "CREATE", None, data.model_dump(mode="json"))
    return get_partner(ctx, partner_id)


def update_partner(ctx: Context, partner_id: str, patch: PartnerPatch) -> Partner:
    before = get_partner(ctx, partner_id)
    values = patch.model_dump(exclude_unset=True, exclude={"aliases", "invoice_registrations"})
    for name in ("name", "is_active"):
        if name in values and values[name] is None:
            raise unprocessable(
                "invalid_partner", "空にできない項目です", [(f"/{name}", "必須です")]
            )
    _check_partner(
        ctx,
        partner_id,
        values.get("name", before.name),
        values.get("default_account_code"),
    )
    if "is_active" in values:
        values["is_active"] = int(values["is_active"])
    if values:
        t = schema.partner
        ctx.connection.execute(t.update().where(t.c.id == partner_id).values(**values))
    if patch.aliases is not None:
        _replace_aliases(ctx, partner_id, patch.aliases)
    if patch.invoice_registrations is not None:
        _replace_registrations(ctx, partner_id, patch.invoice_registrations)
    after = get_partner(ctx, partner_id)
    ctx.audit(
        "partner",
        partner_id,
        "UPDATE",
        before.model_dump(mode="json"),
        after.model_dump(mode="json"),
    )
    return after


def _check_partner(ctx: Context, partner_id: str, name: str, account: str | None) -> None:
    t = schema.partner
    if ctx.connection.execute(select(t.c.id).where(t.c.name == name, t.c.id != partner_id)).first():
        raise conflict("partner_exists", "同じ名前の取引先があります")
    if account is not None:
        check_account_code(ctx, account, "/default_account_code")


def _replace_aliases(ctx: Context, partner_id: str, aliases: list[str]) -> None:
    t = schema.partner_alias
    ctx.connection.execute(t.delete().where(t.c.partner_id == partner_id))
    seen: set[str] = set()
    for i, alias in enumerate(aliases):
        norm = normalize(alias)
        if not norm:
            raise unprocessable(
                "invalid_alias",
                "明細での名前が正しくありません",
                [(f"/aliases/{i}", "文字がありません")],
            )
        if norm in seen:
            continue
        seen.add(norm)
        if ctx.connection.execute(select(t.c.id).where(t.c.alias_norm == norm)).first():
            raise conflict("alias_exists", "明細での名前が、ほかの取引先に登録されています")
        ctx.connection.execute(
            t.insert().values(id=new_id(), partner_id=partner_id, alias=alias, alias_norm=norm)
        )


def _replace_registrations(
    ctx: Context, partner_id: str, registrations: list[InvoiceRegistration]
) -> None:
    t = schema.partner_invoice_registration
    ctx.connection.execute(t.delete().where(t.c.partner_id == partner_id))
    ordered = sorted(registrations, key=lambda r: r.valid_from)
    for earlier, later in pairwise(ordered):
        if later.valid_from <= earlier.valid_to:
            raise unprocessable(
                "period_overlap",
                "登録番号の期間が重なっています",
                [("/invoice_registrations", "期間が重ならないようにしてください")],
            )
    for r in ordered:
        ctx.connection.execute(
            t.insert().values(id=new_id(), partner_id=partner_id, **r.model_dump(mode="json"))
        )


# 仕訳ルール


class PostingRuleInput(Input):
    name: str = Field(min_length=1, max_length=100)
    source_id: str | None = None
    direction: Direction | None = None
    kind_code: KindCode | None = None
    counterparty_pattern: str | None = Field(default=None, max_length=100)
    min_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    max_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    account_code: str
    partner_id: str | None = None
    tax_category_code: str | None = None
    description: str | None = Field(default=None, max_length=200)
    auto_post: bool = False
    is_active: bool = True
    priority: int = Field(default=100, ge=0, le=9999)

    @model_validator(mode="after")
    def _amounts(self) -> Self:
        if self.min_amount and self.max_amount and self.min_amount > self.max_amount:
            raise ValueError("金額の下限が上限より大きくなっています")
        return self


class PostingRulePatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    source_id: str | None = None
    direction: Direction | None = None
    kind_code: KindCode | None = None
    counterparty_pattern: str | None = Field(default=None, max_length=100)
    min_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    max_amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    account_code: str | None = None
    partner_id: str | None = None
    tax_category_code: str | None = None
    description: str | None = Field(default=None, max_length=200)
    auto_post: bool | None = None
    is_active: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=9999)


class PostingRule(PostingRuleInput):
    id: str


class PostingRuleList(Output):
    items: list[PostingRule]


def list_rules(ctx: Context, *, active_only: bool = False) -> PostingRuleList:
    t = schema.posting_rule
    query = select(t).order_by(t.c.priority, t.c.id)
    if active_only:
        query = query.where(t.c.is_active == 1)
    items = []
    for row in ctx.connection.execute(query):
        values = dict(row._mapping)
        values |= {"auto_post": bool(row.auto_post), "is_active": bool(row.is_active)}
        items.append(PostingRule.model_validate(values))
    return PostingRuleList(items=items)


def _find_rule(ctx: Context, rule_id: str) -> PostingRule:
    for item in list_rules(ctx).items:
        if item.id == rule_id:
            return item
    raise not_found("仕訳ルール")


def create_rule(ctx: Context, data: PostingRuleInput) -> PostingRule:
    rule_id = new_id()
    values = _rule_values(ctx, data)
    ctx.connection.execute(schema.posting_rule.insert().values(id=rule_id, **values))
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
    t = schema.posting_rule
    ctx.connection.execute(t.update().where(t.c.id == rule_id).values(**values))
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
    for table, value, pointer in (
        (schema.partner, rule.partner_id, "/partner_id"),
        (schema.import_source, rule.source_id, "/source_id"),
    ):
        exists = select(table.c.id).where(table.c.id == value)
        if value and not ctx.connection.execute(exists).first():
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


ReadOnlyRole = Literal[
    "RECEIVABLE",
    "OWNER_DRAW",
    "OWNER_DRAW_WITHHOLDING",
    "OWNER_CONTRIBUTION",
    "CAPITAL",
    "DEPRECIATION",
    "INPUT_TAX",
    "OUTPUT_TAX",
    "TAX_PAYABLE",
    "INTERIM_TAX_ASSET",
    "INTERIM_TAX_EXPENSE",
]


def role_account(ctx: Context, role: ReadOnlyRole) -> Account:
    t = schema.account
    return _account(ctx.connection.execute(select(t).where(t.c.system_role == role)).one())
