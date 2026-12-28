"""固定資産の台帳への登録と変更。"""

from collections.abc import Sequence
from datetime import date
from typing import Any

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found, unprocessable
from taxrules import RuleMissingError

from books.domain import depreciation as calc
from books.store import assets as store
from books.store.tax import DatabaseRules
from books.types.assets import (
    AssetFields,
    AssetInput,
    AssetList,
    FixedAsset,
    Schedule,
    UnregisteredEntry,
    UnregisteredList,
    UsagePeriod,
)
from books.types.journal import EntryContent, LineInput
from books.types.values import VoidInput
from books.usecase import accounts, journal
from books.usecase.asset_treatments import missing_rule, options
from books.usecase.context import Context
from books.usecase.depreciation import ASSET_LINES, to_model, year_output

# closing_content.py のための、つなぎの再エクスポート
from books.usecase.depreciation import ratio_at_disposal as ratio_at_disposal
from books.usecase.depreciation import results as results
from books.usecase.years import first_book_day, get_year, list_years, year_closed

# 売ると事業所得になる処理。ほかは譲渡所得になる
BUSINESS_INCOME_TREATMENTS = {"EXPENSE", "LUMP_SUM_3Y"}
SCHEDULE_YEARS = 60
# 参照


def list_assets(ctx: Context) -> AssetList:
    return AssetList(items=store.registered(ctx.connection))


def get_asset(ctx: Context, asset_id: str) -> FixedAsset:
    found = store.find(ctx.connection, asset_id)
    if found is None:
        raise not_found("固定資産")
    return found


def unregistered(ctx: Context) -> UnregisteredList:
    """固定資産の科目の借方のうち、台帳に結び付いていないもの。"""
    rows = store.unregistered_acquisitions(
        ctx.connection,
        report_lines=[n for n in ASSET_LINES if n != "ASSET_EXTRA"],
        account_codes=["startup_costs"],
    )
    entries = {e.id: e for e in journal.load_entries(ctx, [row.entry_id for row in rows])}
    return UnregisteredList(
        items=[
            UnregisteredEntry(
                entry=entries[row.entry_id],
                account_code=row.account_code,
                account_name=row.account_name,
                amount=row.amount,
            )
            for row in rows
        ]
    )


# 登録と変更


def create_asset(ctx: Context, data: AssetInput) -> FixedAsset:
    asset_id = new_id()
    _check_closed(ctx, data)
    reduction = _check(ctx, data, None)
    entry_id = data.acquisition_entry_id
    if data.is_converted:
        entry_id = _post_conversion(ctx, data, reduction)
    store.insert(
        ctx.connection,
        asset_id,
        data,
        acquisition_entry_id=entry_id,
        private_use_reduction=reduction,
        created_at=now_utc(),
        actor=ctx.actor,
    )
    _write_periods(ctx, asset_id, data)
    made = get_asset(ctx, asset_id)
    _check_calculation(ctx, made)
    return made


def preview(ctx: Context, data: AssetInput) -> Schedule:
    """登録したときの、資産と償却の予定。"""
    made = create_asset(ctx, data)
    results = calc.schedule(
        to_model(ctx, made),
        made.service_started_on.year + SCHEDULE_YEARS,
        DatabaseRules(ctx.connection),
    )
    # 償却を終えた後の、0 円の年は示さない
    while results and results[-1].depreciation == 0:
        results.pop()
    return Schedule(asset=made, years=[year_output(r, None) for r in results])


def _write_periods(ctx: Context, asset_id: str, data: AssetFields) -> None:
    usages = data.usages or [
        UsagePeriod(business_num=100, business_den=100, valid_from=data.service_started_on)
    ]
    store.replace_usages(ctx.connection, asset_id, [(new_id(), u) for u in usages])
    known = store.optional_amounts(ctx.connection, asset_id)
    wanted = {x.year: x.amount for x in data.optional_amounts}
    for year in known.keys() | wanted.keys():
        if known.get(year) == wanted.get(year):
            continue
        if get_year(ctx, year).state == "CLOSED":
            raise year_closed(year)
        store.set_optional_amount(ctx.connection, asset_id, year, wanted.get(year))


def _check_closed(ctx: Context, data: AssetFields) -> None:
    """締めた年分の償却費と帳簿価額が、後から変わらないこと。"""
    closed = [
        y.year
        for y in list_years(ctx).items
        if y.state == "CLOSED" and y.year >= data.service_started_on.year
    ]
    if closed:
        raise conflict(
            "year_closed",
            f"締めた {closed[0]} 年分の償却費が変わります。"
            "先に、新しい年分から順に締めを解除してください",
            years=closed,
        )


def _check(ctx: Context, data: AssetFields, asset_id: str | None) -> int:
    """登録できる内容であることを確かめ、転用までの減価の額を返す。"""

    def fail(field: str, message: str, code: str = "invalid_asset") -> Problem:
        return unprocessable(code, "固定資産の内容を確かめてください", [(f"/{field}", message)])

    account = accounts.check_account_code(ctx, data.account_code, "/account_code")
    if (
        account.category != "ASSET"
        or account.report_line not in ASSET_LINES
        or account.system_role is not None
    ):
        raise fail("account_code", "固定資産か開業費の科目を選んでください")
    if data.acquired_on > data.service_started_on:
        raise fail("service_started_on", "取得日以後の日にしてください")
    first = first_book_day(ctx).year
    if data.service_started_on.year < first and data.opening_year != first:
        raise fail(
            "opening_year",
            f"帳簿の開始より前に使い始めた資産です。{first} 年の期首の未償却残高を入れてください",
        )
    if data.is_converted and data.opening_year is not None:
        raise fail("is_converted", "期首から引き継ぐ資産では、転用した後の残高を入れてください")
    last = max(y.year for y in list_years(ctx).items)
    if data.service_started_on.year > last:
        raise fail("service_started_on", "先に、その年の年分を作成してください")
    if data.opening_year is None:
        _check_treatment(ctx, data, asset_id, fail)
    if data.acquisition_entry_id and not data.is_converted:
        _check_entry(ctx, data, asset_id, fail)
    for a, b in zip(
        sorted(data.usages, key=lambda u: u.valid_from),
        sorted(data.usages, key=lambda u: u.valid_from)[1:],
        strict=False,
    ):
        if b.valid_from <= a.valid_to:
            raise fail("usages", "事業で使う割合の適用期間が重なっています")
    if not data.is_converted:
        return 0
    if data.useful_life_years is None:
        raise fail("useful_life_years", "耐用年数を入力してください")
    try:
        return calc.private_use_reduction(
            calc.AssetClass(data.asset_class),
            data.acquisition_amount,
            data.useful_life_years,
            data.acquired_on,
            data.service_started_on,
            DatabaseRules(ctx.connection),
        ).result
    except calc.DepreciationInputError as error:
        raise fail(error.code, str(error)) from error
    except RuleMissingError as error:
        raise missing_rule(error) from error


def _check_treatment(ctx: Context, data: AssetFields, asset_id: str | None, fail: Any) -> None:
    found = options(
        ctx,
        asset_class=data.asset_class,
        acquired_on=data.acquired_on,
        service_started_on=data.service_started_on,
        acquisition_amount=data.acquisition_amount,
        is_rental=data.is_rental,
        is_short_lived=data.is_short_lived,
        asset_id=asset_id,
    )
    option = next((x for x in found.items if x.treatment == data.treatment), None)
    if option is None:
        raise fail("treatment", "資産の種類に使えない処理です")
    if not option.is_available:
        is_over = data.treatment == "SMALL_ASSET_SPECIAL" and (option.note or "").startswith("今年")
        raise fail(
            "treatment",
            f"特例の年間の限度額を超えます。{option.note}" if is_over else option.note,
            "special_limit_exceeded" if is_over else "treatment_not_available",
        )


def _check_entry(ctx: Context, data: AssetFields, asset_id: str | None, fail: Any) -> None:
    """取得の仕訳の額が、台帳の額より少なくないこと。"""
    entry = journal.get_entry(ctx, str(data.acquisition_entry_id))
    debit = sum(
        x.amount for x in entry.lines if x.side == "DEBIT" and x.account_code == data.account_code
    )
    others = store.cost_of_entry(ctx.connection, entry.id, data.account_code, asset_id)
    if entry.reversed_by or entry.kind == "REVERSAL" or debit < others + data.acquisition_amount:
        raise fail(
            "acquisition_entry_id",
            f"取得の仕訳の {data.account_code} の額は、残り {max(0, debit - others):,} 円です",
        )


def _post_conversion(ctx: Context, data: AssetFields, reduction: int) -> str:
    """家事用の資産を、転用日の未償却残高で事業に入れる仕訳。"""
    contribution = accounts.role_account(ctx, "OWNER_CONTRIBUTION").code
    amount = data.acquisition_amount - reduction
    return journal.post(
        ctx,
        EntryContent(
            entry_date=data.service_started_on,
            description=f"家事用からの転用 {data.name}"[:200],
            lines=[
                # 家事用の資産を移すだけで、仕入ではない
                LineInput(
                    side="DEBIT",
                    account_code=data.account_code,
                    amount=amount,
                    tax_category_code="purchase_out_of_scope",
                ),
                LineInput(side="CREDIT", account_code=contribution, amount=amount),
            ],
        ),
        kind="NORMAL",
    )


def _check_calculation(ctx: Context, asset: FixedAsset) -> None:
    """使い始めた年分から計算できること。"""
    model = to_model(ctx, asset)
    try:
        calc.schedule(
            model, max(y.year for y in list_years(ctx).items), DatabaseRules(ctx.connection)
        )
    except calc.DepreciationInputError as error:
        raise unprocessable(
            "invalid_asset",
            "固定資産の内容を確かめてください",
            [(f"/{error.code}", str(error))],
        ) from error
    except RuleMissingError as error:
        raise missing_rule(error) from error


def update_asset(ctx: Context, asset_id: str, data: AssetInput) -> FixedAsset:
    """すべての項目を送る。締めた年分で償却を計上した資産では、計算に使う値を変えられない。"""
    before = editable_asset(ctx, asset_id)
    if before.is_converted != data.is_converted:
        raise conflict(
            "asset_in_use", "転用かどうかは変えられません。取り消してから、登録し直してください"
        )
    if before.is_converted:
        data = data.model_copy(update={"acquisition_entry_id": before.acquisition_entry_id})
    basis = (
        "account_code",
        "asset_class",
        "acquired_on",
        "service_started_on",
        "acquisition_amount",
        "treatment",
        "useful_life_years",
        "opening_year",
        "opening_book_amount",
        "opening_revised_cost_amount",
    )
    changed = [n for n in basis if getattr(before, n) != getattr(data, n)]
    if changed and (before.is_fixed or before.disposal):
        raise conflict(
            "asset_in_use",
            "締めた年分で償却したか、除却や売却をした資産では、計算に使う値を変えられません",
            fields=changed,
        )
    if before.is_fixed:
        _check_past_usages(ctx, before, data)
    reduction = before.private_use_reduction_amount
    if changed:
        _check_closed(ctx, data)
        reduction = _check(ctx, data, asset_id)
    entry_id = data.acquisition_entry_id
    if before.is_converted and changed:
        assert before.acquisition_entry is not None
        journal.reverse(ctx, before.acquisition_entry.id, "固定資産の変更")
        entry_id = _post_conversion(ctx, data, reduction)
    store.update(
        ctx.connection,
        asset_id,
        data,
        acquisition_entry_id=entry_id,
        private_use_reduction=reduction,
    )
    _write_periods(ctx, asset_id, data)
    ctx.audit(
        "fixed_asset",
        asset_id,
        "UPDATE",
        before.model_dump(mode="json", include=set(AssetFields.model_fields)),
        data.model_dump(mode="json"),
    )
    after = get_asset(ctx, asset_id)
    _check_calculation(ctx, after)
    return after


def _check_past_usages(ctx: Context, before: FixedAsset, data: AssetFields) -> None:
    """締めた年分の、事業で使う割合を変えていないこと。"""
    closed = [y.year for y in list_years(ctx).items if y.state == "CLOSED"]
    days = {
        day
        for u in (*before.usages, *data.usages)
        for day in (u.valid_from, u.valid_to)
        if day.year <= max(closed)
    } | {before.service_started_on, date(max(closed), 12, 31)}

    def ratio(usages: Sequence[UsagePeriod], day: date) -> tuple[int, int] | None:
        return next(
            ((u.business_num, u.business_den) for u in usages if u.valid_from <= day <= u.valid_to),
            None,
        )

    if any(ratio(before.usages, day) != ratio(data.usages, day) for day in days):
        raise conflict(
            "asset_in_use",
            "締めた年分の、事業で使う割合は変えられません。新しい割合を、適用期間を分けて足してください",
        )


def void_asset(ctx: Context, asset_id: str, data: VoidInput) -> FixedAsset:
    """誤って登録した資産を、台帳から除く。"""
    before = editable_asset(ctx, asset_id)
    if before.is_fixed or before.disposal:
        raise conflict(
            "asset_in_use", "締めた年分で償却したか、除却や売却をした資産は、取り消せません"
        )
    for h in before.history:
        if h.entry:
            journal.reverse(ctx, h.entry.id, data.reason)
    store.delete_results_of_asset(ctx.connection, asset_id)
    if before.is_converted and before.acquisition_entry:
        journal.reverse(ctx, before.acquisition_entry.id, data.reason)
    values = {"voided_at": now_utc(), "void_reason": data.reason}
    store.void(ctx.connection, asset_id, voided_at=values["voided_at"], reason=data.reason)
    ctx.audit("fixed_asset", asset_id, "VOID", None, values)
    return get_asset(ctx, asset_id)


def editable_asset(ctx: Context, asset_id: str) -> FixedAsset:
    found = get_asset(ctx, asset_id)
    if found.voided_at:
        raise conflict("asset_voided", "取り消した固定資産です")
    return found
