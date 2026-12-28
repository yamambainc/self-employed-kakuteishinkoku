"""取込元と、取り込んだ明細。"""

from datetime import date, timedelta

from service_platform.clock import now_utc, today_jst
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable

from books.domain.coverage import (
    Coverage,
)
from books.domain.statement import Nature
from books.store import source_lines
from books.store import sources as store
from books.types.sources import (
    BalanceConfirmationInput,
    BalanceConfirmationList,
    ExcludeInput,
    ImportSource,
    ImportSourceInput,
    ImportSourceList,
    ImportSourcePatch,
    SourceLine,
    SourceLinePage,
    SourceLineQuery,
)
from books.usecase import accounts
from books.usecase.context import Context
from books.usecase.statement_periods import missing, periods
from books.usecase.years import first_book_day


def coverages(ctx: Context, source_id: str) -> list[Coverage]:
    return store.coverages(ctx.connection, source_id)


def list_sources(ctx: Context) -> ImportSourceList:
    return ImportSourceList(items=[_source(ctx, x) for x in store.registered(ctx.connection)])


def _source(ctx: Context, source: store.StoredSource) -> ImportSource:
    has_imports = bool(store.coverages(ctx.connection, source.id))
    end = today_jst().replace(day=1) - timedelta(days=1)
    if source.closed_on:
        end = min(end, source.closed_on)
    # 利用明細は残高を動かさず、期間の抜けを確かめる必要が無い
    is_checked = has_imports and source.nature == Nature.LEDGER
    before = 0
    if source.nature == Nature.LEDGER and source.booking_started_on:
        before = store.count_lines_before(ctx.connection, source.id, source.booking_started_on)
    return ImportSource(
        id=source.id,
        name=source.name,
        nature=source.nature,
        ledger_account_code=source.ledger_account_code,
        ledger_account_name=source.ledger_account_name,
        parent_source_id=source.parent_source_id,
        booking_started_on=source.booking_started_on,
        opened_on=source.opened_on,
        closed_on=source.closed_on,
        account_label=source.account_label,
        has_imports=has_imports,
        before_booking_count=before,
        unbooked_count=len(unbooked_lines(ctx, source.id)),
        missing_periods=periods(missing(ctx, source, end)) if is_checked else [],
    )


def list_balances(ctx: Context, source_id: str) -> BalanceConfirmationList:
    get_source(ctx, source_id)
    return BalanceConfirmationList(items=store.confirmations(ctx.connection, source_id))


def confirm_balance(
    ctx: Context, source_id: str, data: BalanceConfirmationInput
) -> BalanceConfirmationList:
    if get_source(ctx, source_id).nature != Nature.LEDGER:
        raise unprocessable("invalid_import_source", "残高のある口座やカードではありません")
    store.insert_confirmation(
        ctx.connection, new_id(), source_id, data, confirmed_at=now_utc(), actor=ctx.actor
    )
    return list_balances(ctx, source_id)


def _booking_start(ctx: Context, account_category: str, chosen: date | None) -> date:
    """取引を作り始める日。

    資産の口座の残高は期首残高から続くので、帳簿の開始日から始める。
    カードは、引き落としの仕訳で内訳を計上していた分と重ならないように、利用者が決められる。
    """
    first = first_book_day(ctx)
    pointer = "/booking_started_on"
    if chosen is None or chosen == first:
        return first
    if account_category == "ASSET":
        raise unprocessable(
            "invalid_import_source",
            "預金などの口座では、取引を作り始める日を選べません",
            [(pointer, f"帳簿の開始日（{first}）から始めます")],
        )
    if chosen < first:
        raise unprocessable(
            "invalid_import_source",
            "取引を作り始める日が、帳簿の開始日より前です",
            [(pointer, f"{first} 以後の日にしてください")],
        )
    return chosen


def get_source(ctx: Context, source_id: str) -> ImportSource:
    for item in list_sources(ctx).items:
        if item.id == source_id:
            return item
    raise not_found("取込元")


def create_source(ctx: Context, data: ImportSourceInput) -> ImportSource:
    start: date | None = None
    if data.ledger_account_code:
        account = accounts.check_account_code(ctx, data.ledger_account_code, "/ledger_account_code")
        if account.category not in ("ASSET", "LIABILITY"):
            raise unprocessable(
                "invalid_import_source",
                "残高を持つ科目を選んでください",
                [("/ledger_account_code", "資産か負債の科目を選んでください")],
            )
        start = _booking_start(ctx, account.category, data.booking_started_on)
    if data.parent_source_id and get_source(ctx, data.parent_source_id).nature != Nature.LEDGER:
        raise unprocessable(
            "invalid_import_source",
            "親の取込元が正しくありません",
            [("/parent_source_id", "口座かカードを選んでください")],
        )
    others = store.registered(ctx.connection)
    for is_used, title in (
        (data.name in {x.name for x in others}, "同じ名前の取込元があります"),
        (
            data.ledger_account_code is not None
            and data.ledger_account_code in {x.ledger_account_code for x in others},
            "この科目は、ほかの取込元が使っています。マスタで、この口座の科目を追加してください",
        ),
        (
            data.external_account_hash is not None
            and data.external_account_hash in {x.external_account_hash for x in others},
            "この口座は登録済みです",
        ),
    ):
        if is_used:
            raise conflict("import_source_exists", title)
    source_id = new_id()
    values = {
        **data.model_dump(mode="json"),
        "booking_started_on": start.isoformat() if start else None,
    }
    store.insert(ctx.connection, source_id, values)
    ctx.audit("import_source", source_id, "CREATE", None, values)
    return get_source(ctx, source_id)


def update_source(ctx: Context, source_id: str, patch: ImportSourcePatch) -> ImportSource:
    before = get_source(ctx, source_id)
    values = patch.model_dump(mode="json", exclude_unset=True)
    if "name" in values:
        others = [x for x in store.registered(ctx.connection) if x.id != source_id]
        if values["name"] is None or values["name"] in {x.name for x in others}:
            raise conflict("import_source_exists", "同じ名前の取込元があります")
    if "booking_started_on" in values:
        _check_new_start(ctx, before, patch.booking_started_on)
    if values:
        store.update(ctx.connection, source_id, values)
        ctx.audit("import_source", source_id, "UPDATE", before.model_dump(mode="json"), values)
    return get_source(ctx, source_id)


def _check_new_start(ctx: Context, source: ImportSource, chosen: date | None) -> None:
    if source.ledger_account_code is None or chosen is None:
        raise unprocessable(
            "invalid_import_source",
            "取引を作り始める日が正しくありません",
            [("/booking_started_on", "カードに、日付を指定してください")],
        )
    account = accounts.check_account_code(ctx, source.ledger_account_code, "/booking_started_on")
    _booking_start(ctx, account.category, chosen)
    if source.has_imports and source.booking_started_on and chosen > source.booking_started_on:
        raise conflict(
            "import_source_in_use", "取り込んだ後は、取引を作り始める日を早めることだけができます"
        )


def unbooked_lines(ctx: Context, source_id: str) -> list[str]:
    """取引を作り始める日以後で、まだ取引になっていない明細。"""
    return store.unbooked_lines(ctx.connection, source_id)


# 明細


def search_lines(
    ctx: Context, query: SourceLineQuery, cursor: str | None, limit: int
) -> SourceLinePage:
    return source_lines.search(ctx.connection, query, cursor, limit)


def get_line(ctx: Context, line_id: str) -> SourceLine:
    found = source_lines.load(ctx.connection, [line_id])
    if not found:
        raise not_found("明細")
    return found[0]


def exclude_line(ctx: Context, line_id: str, data: ExcludeInput) -> SourceLine:
    line = get_line(ctx, line_id)
    if line.nature != Nature.DETAIL:
        raise unprocessable(
            "not_excludable", "口座やカードの明細は、残高を合わせるため対象外にできません"
        )
    if line.transaction_id:
        raise conflict("already_linked", "先に結び付けを取り消してください")
    source_lines.exclude(ctx.connection, line_id, excluded_at=now_utc(), reason=data.reason)
    ctx.audit("source_line", line_id, "UPDATE", None, {"excluded_reason": data.reason})
    return get_line(ctx, line_id)
