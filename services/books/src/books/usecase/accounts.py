"""勘定科目と税区分の登録と変更。"""

from typing import Any

from closing_contract import REPORT_LINES, Category
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import Row, select

from books.domain.chart import ACCOUNTS, TAX_CATEGORIES
from books.store import accounts as store
from books.store import schema
from books.types.accounts import (
    Account,
    AccountInput,
    AccountList,
    AccountPatch,
    ReadOnlyRole,
    ReportLine,
    ReportLineList,
    TaxCategoryList,
)
from books.usecase.context import Context


def load_initial_chart(ctx: Context) -> None:
    """足りない科目と税区分だけを登録する。利用者が変えた名前は書き換えない。"""
    known = {t.code for t in store.tax_categories(ctx.connection)}
    for i, t in enumerate(TAX_CATEGORIES):
        if t.code not in known:
            store.insert_initial_tax_category(ctx.connection, t, i)
    accounts = store.registered(ctx.connection)
    known = {a.code for a in accounts}
    names = {a.name for a in accounts}
    for i, a in enumerate(ACCOUNTS):
        if a.code not in known:
            # 後の版で足した科目と同じ名前を、利用者が先に使っていることがある
            name = f"{a.name}（初期の科目）" if a.name in names else a.name
            store.insert_initial(ctx.connection, a, name=name, sort_order=(i + 1) * 10)


# 勘定科目


def list_report_lines() -> ReportLineList:
    return ReportLineList(
        items=[
            ReportLine(code=k, name=x.name, category=x.category) for k, x in REPORT_LINES.items()
        ]
    )


def list_tax_categories(ctx: Context) -> TaxCategoryList:
    return TaxCategoryList(items=store.tax_categories(ctx.connection))


def list_accounts(ctx: Context) -> AccountList:
    return AccountList(items=store.registered(ctx.connection))


def _find_account(ctx: Context, code: str) -> Account:
    found = store.find(ctx.connection, code)
    if found is None:
        raise not_found("勘定科目")
    return found


def create_account(ctx: Context, data: AccountInput) -> Account:
    if store.find(ctx.connection, data.code):
        raise conflict("account_exists", "同じ科目が登録されています")
    _check_account_name(ctx, data.name, None)
    category = _check_account(ctx, data.report_line, data.default_tax_category)
    values = store.insert(ctx.connection, data, category)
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
        if "is_active" in values:
            values["is_active"] = int(values["is_active"])
        store.update(ctx.connection, code, values)
        ctx.audit("account", code, "UPDATE", before.model_dump(), values)
    return _find_account(ctx, code)


def _check_account_name(ctx: Context, name: str, code: str | None) -> None:
    if store.is_name_used(ctx.connection, name, code):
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
    if store.find_tax_category(ctx.connection, code) is None:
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


def role_account(ctx: Context, role: ReadOnlyRole) -> Account:
    return store.by_role(ctx.connection, role)
