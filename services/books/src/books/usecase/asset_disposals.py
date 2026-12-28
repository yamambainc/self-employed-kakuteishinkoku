"""除却、売却、家事への転用。"""

from dataclasses import asdict

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, unprocessable

from books.domain import asset_disposal as disposal
from books.domain import depreciation as calc
from books.domain.depreciation.periods import ratio_on
from books.store import accounts as stored_accounts
from books.store import assets as store
from books.types.assets import (
    DisposalInput,
    FixedAsset,
)
from books.types.journal import EntryContent, LineInput
from books.types.values import VoidInput
from books.types.years import FiscalYear
from books.usecase import accounts, journal
from books.usecase.assets import editable_asset, get_asset
from books.usecase.context import Context
from books.usecase.depreciation import KIND, calculate_year, planned_entry, to_model
from books.usecase.years import get_year, year_closed


def dispose(ctx: Context, asset_id: str, data: DisposalInput) -> FixedAsset:
    """その年の償却を計上してから、残った帳簿価額を除く。"""
    before = editable_asset(ctx, asset_id)
    if before.disposal:
        raise conflict("already_disposed", "除却か売却を登録済みです")
    if before.asset_class == "DEFERRED":
        raise conflict("not_disposable", "開業費は、年分の設定で廃業日を入れると、残りを償却します")
    if data.disposed_on < before.service_started_on:
        raise unprocessable(
            "invalid_disposal",
            "使い始めた日より前の日です",
            [("/disposed_on", f"{before.service_started_on} 以後の日にしてください")],
        )
    year = get_year(ctx, data.disposed_on.year)
    if year.state == "CLOSED":
        raise year_closed(year.year)
    if any(h.year > year.year for h in before.history):
        raise conflict("later_year_depreciated", "後の年分で、償却を計上しています")
    _check_disposal(ctx, before, data, year)
    disposal_id = new_id()
    store.insert_disposal(
        ctx.connection, disposal_id, asset_id, data, created_at=now_utc(), actor=ctx.actor
    )
    asset = get_asset(ctx, asset_id)
    book = _depreciate_now(ctx, asset, year.year)
    for entry in _entries(ctx, asset, data, book):
        entry_id = journal.post(
            ctx,
            EntryContent(
                entry_date=data.disposed_on,
                description=f"{entry.title} {asset.name}"[:200],
                lines=[LineInput(**asdict(x)) for x in entry.lines],
            ),
            kind="NORMAL",
        )
        store.insert_disposal_entry(ctx.connection, disposal_id, entry_id)
    return get_asset(ctx, asset_id)


def _check_disposal(ctx: Context, asset: FixedAsset, data: DisposalInput, year: FiscalYear) -> None:
    def fail(field: str, message: str) -> Problem:
        return unprocessable(
            "invalid_disposal", "除却や売却の内容を確かめてください", [(f"/{field}", message)]
        )

    if data.cash_account_code:
        account = accounts.check_account_code(ctx, data.cash_account_code, "/cash_account_code")
        if (
            account.category not in ("ASSET", "LIABILITY", "EQUITY")
            or account.system_role == "RECEIVABLE"
            or account.code == asset.account_code
        ):
            raise fail("cash_account_code", "預金や現金などの科目を選んでください")
    if _tax_side(ctx, data.tax_category_code) != "SALE":
        raise fail("tax_category_code", "売上の税区分を選んでください")
    starts = year.settings.taxable_from
    if (
        data.kind == "PRIVATE_USE"
        and data.proceeds_amount == 0
        and year.settings.consumption_tax_method != "EXEMPT"
        and starts
        and data.disposed_on >= starts
    ):
        # 消費税では、その時の時価で譲渡したものとみなす
        raise fail("proceeds_amount", "課税事業者の年分では、転用した時の時価を入力してください")


def _tax_side(ctx: Context, code: str) -> str | None:
    found = stored_accounts.find_tax_category(ctx.connection, code)
    return found.side if found else None


def _depreciate_now(ctx: Context, asset: FixedAsset, year: int) -> int:
    """この資産だけの、その年分の償却を計上し、残った帳簿価額を返す。"""
    try:
        result = calculate_year(ctx, asset, year)
    except calc.DepreciationInputError as error:
        raise unprocessable(
            "invalid_disposal", str(error), [("/disposed_on", "計算できません")]
        ) from error
    saved = next((h for h in asset.history if h.year == year), None)
    if saved and saved.entry:
        journal.reverse(ctx, saved.entry.id, "除却や売却による作り直し")
    store.delete_results_of_asset(ctx.connection, asset.id, year)
    if result is None:
        return 0
    planned = planned_entry(ctx, asset, result)
    entry_id = None
    if planned:
        entry_id = journal.post(
            ctx,
            EntryContent(
                entry_date=planned.entry_date,
                description=planned.description,
                lines=[LineInput(**x.model_dump()) for x in planned.lines],
            ),
            kind="ADJUSTMENT",
            adjustment_type=KIND,
        )
    store.insert_result(ctx.connection, asset.id, entry_id, result)
    return result.closing_book


def _entries(
    ctx: Context, asset: FixedAsset, data: DisposalInput, book: int
) -> list[disposal.Entry]:
    found = disposal.Disposal(
        kind=data.kind,
        treatment=asset.treatment,
        book=book,
        ratio=ratio_on(to_model(ctx, asset).usages, data.disposed_on),
        proceeds=data.proceeds_amount,
        insurance=data.insurance_amount,
        expense=data.expense_amount,
        tax_category_code=data.tax_category_code,
    )
    tax = 0
    if data.kind == "RETIRED":
        if data.proceeds_amount + data.insurance_amount > found.removed:
            raise unprocessable(
                "invalid_disposal",
                "廃材の価額と保険金が、帳簿価額より多くなっています",
                [
                    (
                        "/proceeds_amount",
                        f"帳簿価額の {found.removed:,} 円までにし、"
                        "残りは雑収入などの仕訳で登録してください",
                    )
                ],
            )
        tax = journal.output_tax(
            ctx, found.taxable_proceeds, data.tax_category_code, data.disposed_on
        )
    used = disposal.Accounts(
        asset=asset.account_code,
        cash=data.cash_account_code or "",
        owner_draw=accounts.role_account(ctx, "OWNER_DRAW").code,
        owner_contribution=accounts.role_account(ctx, "OWNER_CONTRIBUTION").code,
    )
    return disposal.entries(found, used, proceeds_tax=tax)


def void_disposal(ctx: Context, asset_id: str, data: VoidInput) -> FixedAsset:
    """除却や売却と、その年の償却を打ち消し、資産を使用中に戻す。"""
    asset = editable_asset(ctx, asset_id)
    if not asset.disposal:
        raise conflict("not_disposed", "除却も売却も登録していません")
    year = asset.disposal.disposed_on.year
    if get_year(ctx, year).state == "CLOSED":
        raise year_closed(year)
    if any(h.year > year for h in asset.history):
        raise conflict(
            "later_year_depreciated",
            "後の年分で償却を計上しています。後の年分の償却から直してください",
        )
    for ref in asset.disposal.entries:
        journal.reverse(ctx, ref.id, data.reason)
    for h in asset.history:
        if h.year == year:
            if h.entry:
                journal.reverse(ctx, h.entry.id, data.reason)
            store.delete_results_of_asset(ctx.connection, asset_id, year)
    store.void_disposal(ctx.connection, asset_id, voided_at=now_utc(), reason=data.reason)
    return get_asset(ctx, asset_id)
