"""取引先の登録と変更。"""

from itertools import pairwise

from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable

from books.domain.names import normalize
from books.store import partners as store
from books.types.partners import (
    InvoiceRegistration,
    Partner,
    PartnerInput,
    PartnerList,
    PartnerPatch,
)
from books.usecase.accounts import check_account_code
from books.usecase.context import Context


def list_partners(ctx: Context) -> PartnerList:
    return PartnerList(items=store.registered(ctx.connection))


def get_partner(ctx: Context, partner_id: str) -> Partner:
    for item in list_partners(ctx).items:
        if item.id == partner_id:
            return item
    raise not_found("取引先")


def create_partner(ctx: Context, data: PartnerInput) -> Partner:
    partner_id = new_id()
    _check_partner(ctx, partner_id, data.name, data.default_account_code)
    columns = data.model_dump(exclude={"aliases", "invoice_registrations"})
    store.insert(ctx.connection, partner_id, columns)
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
        store.update(ctx.connection, partner_id, values)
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
    if store.is_name_used(ctx.connection, name, partner_id):
        raise conflict("partner_exists", "同じ名前の取引先があります")
    if account is not None:
        check_account_code(ctx, account, "/default_account_code")


def _replace_aliases(ctx: Context, partner_id: str, aliases: list[str]) -> None:
    store.delete_aliases(ctx.connection, partner_id)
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
        if store.is_alias_used(ctx.connection, norm):
            raise conflict("alias_exists", "明細での名前が、ほかの取引先に登録されています")
        store.insert_alias(ctx.connection, new_id(), partner_id, alias=alias, normalized=norm)


def _replace_registrations(
    ctx: Context, partner_id: str, registrations: list[InvoiceRegistration]
) -> None:
    ordered = sorted(registrations, key=lambda r: r.valid_from)
    for earlier, later in pairwise(ordered):
        if later.valid_from <= earlier.valid_to:
            raise unprocessable(
                "period_overlap",
                "登録番号の期間が重なっています",
                [("/invoice_registrations", "期間が重ならないようにしてください")],
            )
    store.replace_registrations(ctx.connection, partner_id, [(new_id(), r) for r in ordered])
