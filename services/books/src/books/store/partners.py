"""取引先と、明細での名前、適格請求書発行事業者の登録。"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from sqlalchemy import Connection, select

from books.store import schema
from books.types.partners import InvoiceRegistration, Partner


def registered(connection: Connection) -> list[Partner]:
    """使わない取引先も含む、すべての取引先。名前の順。"""
    p, a, r = schema.partner, schema.partner_alias, schema.partner_invoice_registration
    aliases: dict[str, list[str]] = defaultdict(list)
    for row in connection.execute(select(a).order_by(a.c.id)):
        aliases[row.partner_id].append(row.alias)
    registrations: dict[str, list[InvoiceRegistration]] = defaultdict(list)
    for row in connection.execute(select(r).order_by(r.c.valid_from)):
        registrations[row.partner_id].append(
            InvoiceRegistration(
                registration_no=row.registration_no,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
            )
        )
    return [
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
        for row in connection.execute(select(p).order_by(p.c.name))
    ]


def known_ids(connection: Connection, partner_ids: Iterable[str]) -> set[str]:
    """partner_ids のうち、登録してあるもの。"""
    p, wanted = schema.partner, list(partner_ids)
    if not wanted:
        return set()
    return set(connection.execute(select(p.c.id).where(p.c.id.in_(wanted))).scalars())


def names(connection: Connection, partner_ids: Iterable[str]) -> dict[str, str]:
    """ID ごとの名前。名前の順。"""
    p = schema.partner
    query = select(p.c.id, p.c.name).where(p.c.id.in_(list(partner_ids)))
    return {r.id: r.name for r in connection.execute(query.order_by(p.c.name, p.c.id))}


def normalized_aliases(connection: Connection) -> list[tuple[str, str]]:
    """取引先の ID と、正規化した明細での名前。"""
    a = schema.partner_alias
    return [(r[0], r[1]) for r in connection.execute(select(a.c.partner_id, a.c.alias_norm))]


def is_name_used(connection: Connection, name: str, except_id: str) -> bool:
    p = schema.partner
    same = select(p.c.id).where(p.c.name == name, p.c.id != except_id)
    return connection.execute(same).first() is not None


def insert(connection: Connection, partner_id: str, values: Mapping[str, Any]) -> None:
    connection.execute(schema.partner.insert().values(id=partner_id, is_active=1, **values))


def update(connection: Connection, partner_id: str, values: Mapping[str, Any]) -> None:
    p = schema.partner
    connection.execute(p.update().where(p.c.id == partner_id).values(**values))


# 明細での名前


def delete_aliases(connection: Connection, partner_id: str) -> None:
    a = schema.partner_alias
    connection.execute(a.delete().where(a.c.partner_id == partner_id))


def is_alias_used(connection: Connection, normalized: str) -> bool:
    a = schema.partner_alias
    return (
        connection.execute(select(a.c.id).where(a.c.alias_norm == normalized)).first() is not None
    )


def insert_alias(
    connection: Connection, alias_id: str, partner_id: str, *, alias: str, normalized: str
) -> None:
    connection.execute(
        schema.partner_alias.insert().values(
            id=alias_id, partner_id=partner_id, alias=alias, alias_norm=normalized
        )
    )


# 適格請求書発行事業者の登録


def replace_registrations(
    connection: Connection,
    partner_id: str,
    registrations: Iterable[tuple[str, InvoiceRegistration]],
) -> None:
    """登録を、ID と内容の組で置き換える。"""
    r = schema.partner_invoice_registration
    connection.execute(r.delete().where(r.c.partner_id == partner_id))
    for registration_id, x in registrations:
        connection.execute(
            r.insert().values(
                id=registration_id, partner_id=partner_id, **x.model_dump(mode="json")
            )
        )


def is_invoice_issuer(connection: Connection, partner_id: str, day: date) -> bool:
    """day に、適格請求書発行事業者の登録があるか。"""
    r = schema.partner_invoice_registration
    found = select(r.c.id).where(
        r.c.partner_id == partner_id,
        r.c.valid_from <= day.isoformat(),
        r.c.valid_to >= day.isoformat(),
    )
    return connection.execute(found).first() is not None
