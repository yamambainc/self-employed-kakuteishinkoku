"""取込元と、取り込んだ期間、残高の確認。"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection, Row, exists, func, select

from books.domain.coverage import Coverage
from books.domain.statement import Direction, LineState, Nature
from books.store import schema
from books.types.sources import BalanceConfirmation, BalanceConfirmationInput

# 取込元


@dataclass(frozen=True)
class StoredSource:
    """取込元の列。期間の抜けなどの、計算で求める値を除く。"""

    id: str
    name: str
    nature: Nature
    ledger_account_code: str | None
    ledger_account_name: str | None
    parent_source_id: str | None
    booking_started_on: date | None
    opened_on: date | None
    closed_on: date | None
    account_label: str | None
    external_account_hash: str | None


def _query() -> Any:
    s, a = schema.import_source, schema.account
    return select(s, a.c.name.label("ledger_account_name")).outerjoin(
        a, a.c.code == s.c.ledger_account_code
    )


def _source(row: Row[Any]) -> StoredSource:
    def day(value: str | None) -> date | None:
        return date.fromisoformat(value) if value else None

    return StoredSource(
        id=row.id,
        name=row.name,
        nature=row.nature,
        ledger_account_code=row.ledger_account_code,
        ledger_account_name=row.ledger_account_name,
        parent_source_id=row.parent_source_id,
        booking_started_on=day(row.booking_started_on),
        opened_on=day(row.opened_on),
        closed_on=day(row.closed_on),
        account_label=row.account_label,
        external_account_hash=row.external_account_hash,
    )


def registered(connection: Connection) -> list[StoredSource]:
    """口座とカードを先に、利用明細を後に、名前の順に並べる。"""
    s = schema.import_source
    rows = connection.execute(_query().order_by(s.c.nature.desc(), s.c.name)).all()
    return [_source(r) for r in rows]


def find(connection: Connection, source_id: str) -> StoredSource | None:
    row = connection.execute(_query().where(schema.import_source.c.id == source_id)).one_or_none()
    return _source(row) if row else None


def find_by_account(connection: Connection, account_hash: str) -> StoredSource | None:
    """口座番号のハッシュが同じ取込元。"""
    s = schema.import_source
    row = connection.execute(
        _query().where(s.c.external_account_hash == account_hash)
    ).one_or_none()
    return _source(row) if row else None


def insert(connection: Connection, source_id: str, values: Mapping[str, Any]) -> None:
    connection.execute(schema.import_source.insert().values(id=source_id, **values))


def update(connection: Connection, source_id: str, values: Mapping[str, Any]) -> None:
    s = schema.import_source
    connection.execute(s.update().where(s.c.id == source_id).values(**values))


# 取り込んだ期間


def coverages(connection: Connection, source_id: str) -> list[Coverage]:
    """ファイルごとの、対象の期間と、その前後の残高。"""
    f = schema.import_file
    rows = connection.execute(select(f).where(f.c.source_id == source_id))
    return [
        Coverage(
            date.fromisoformat(r.period_from),
            date.fromisoformat(r.period_to),
            date.fromisoformat(r.exported_on),
            r.opening_amount,
            r.closing_amount,
        )
        for r in rows
    ]


def opening_amount(connection: Connection, account_code: str | None) -> int:
    """期首残高の仕訳の、科目の額。借方を正とする。"""
    x = schema.posted_line
    total = connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0)).where(
            x.c.account_code == account_code, x.c.base_kind == "OPENING"
        )
    ).scalar_one()
    return int(total)


def daily_totals(connection: Connection, source_id: str) -> dict[date, int]:
    """日ごとの、入金から出金を引いた額。確定した明細だけを数える。"""
    x = schema.source_line
    return {
        date.fromisoformat(r.line_date): r.total
        for r in connection.execute(
            select(
                x.c.line_date,
                func.sum(func.iif(x.c.direction == Direction.IN, x.c.amount, -x.c.amount)).label(
                    "total"
                ),
            )
            .where(x.c.source_id == source_id, x.c.state == LineState.CONFIRMED)
            .group_by(x.c.line_date)
        )
    }


def count_lines_before(connection: Connection, source_id: str, day: date) -> int:
    x = schema.source_line
    return connection.execute(
        select(func.count()).where(x.c.source_id == source_id, x.c.line_date < day.isoformat())
    ).scalar_one()


def unbooked_lines(connection: Connection, source_id: str) -> list[str]:
    """取引を作り始める日以後の、確定した明細のうち、取引になっていないもの。口座とカードだけ。"""
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    return list(
        connection.execute(
            select(x.c.id)
            .join(i, i.c.id == x.c.source_id)
            .where(
                i.c.id == source_id,
                i.c.nature == Nature.LEDGER,
                x.c.state == LineState.CONFIRMED,
                x.c.line_date >= i.c.booking_started_on,
                ~exists().where(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None)),
            )
            .order_by(x.c.line_date, x.c.id)
        ).scalars()
    )


# 残高の確認


def confirmations(connection: Connection, source_id: str) -> list[BalanceConfirmation]:
    """残高の日の、新しい順。"""
    k = schema.source_balance_confirmation
    rows = connection.execute(
        select(k).where(k.c.source_id == source_id).order_by(k.c.as_of.desc(), k.c.id.desc())
    )
    return [
        BalanceConfirmation(
            id=r.id,
            covered_from=r.covered_from,
            as_of=r.as_of,
            amount=r.amount,
            confirmed_at=r.confirmed_at,
        )
        for r in rows
    ]


def insert_confirmation(
    connection: Connection,
    confirmation_id: str,
    source_id: str,
    data: BalanceConfirmationInput,
    *,
    confirmed_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.source_balance_confirmation.insert().values(
            id=confirmation_id,
            source_id=source_id,
            confirmed_at=confirmed_at,
            actor=actor,
            **data.model_dump(mode="json"),
        )
    )
