"""YAML の値をデータベースに取り込む。"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import Connection, MetaData, delete, insert, select, update

from taxrules.codes import RuleCode
from taxrules.model import Rule, RuleRow, RuleSet
from taxrules.source import read_rules
from taxrules.tables import define_tables

TABLES = define_tables(MetaData())
"""読み書きに使う定義。サービスのマイグレーションの対象には、サービスが作った定義を使う。"""


def load(connection: Connection, codes: Iterable[RuleCode[Any]]) -> None:
    """使う種類だけを、呼び出した側のトランザクションの中で取り込む。

    値が同じなら何も書かない。適用期間の始まりが同じ行は、id を保って更新する。
    仕訳行が id を参照しているため。
    使わなくなった種類は消す。参照されている適用期間が消えるときは、外部キーのエラーになる。
    """
    rules = read_rules(codes)
    used = [rule.code for rule in rules]
    connection.execute(delete(TABLES.rule_set).where(TABLES.rule_set.c.rule_code.not_in(used)))
    connection.execute(delete(TABLES.rule).where(TABLES.rule.c.code.not_in(used)))
    for rule in rules:
        _sync(connection, rule)


def row_values(row: RuleRow) -> dict[str, Any]:
    return {
        "key1": row.key1,
        "key2": row.key2,
        "lower_amount": row.lower,
        "upper_amount": row.upper,
        "amount": row.amount,
        "pre_divisor": row.pre_divisor,
        "pre_unit": row.pre_unit,
        "rate_num": row.ratio.num if row.ratio else None,
        "rate_den": row.ratio.den if row.ratio else None,
        "offset_amount": row.offset,
    }


def _set_values(rule_set: RuleSet) -> dict[str, Any]:
    return {
        "valid_to": rule_set.valid_to.isoformat(),
        "source_title": rule_set.source_title,
        "source_url": rule_set.source_url,
    }


def _sync(connection: Connection, rule: Rule) -> None:
    table = TABLES.rule
    values = {
        "name": rule.name,
        "date_basis": rule.date_basis,
        "rounding": rule.rounding,
        "rounding_unit": rule.rounding_unit,
    }
    current = connection.execute(select(table).where(table.c.code == rule.code)).one_or_none()
    if current is None:
        connection.execute(insert(table).values(code=rule.code, **values))
    elif dict(current._mapping) != {"code": rule.code, **values}:
        connection.execute(update(table).where(table.c.code == rule.code).values(**values))
    _sync_sets(connection, rule)


def _sync_sets(connection: Connection, rule: Rule) -> None:
    table = TABLES.rule_set
    wanted = {s.valid_from.isoformat(): s for s in rule.sets}
    stored = {
        row.valid_from: row
        for row in connection.execute(select(table).where(table.c.rule_code == rule.code))
    }
    for start in stored.keys() - wanted.keys():
        connection.execute(delete(table).where(table.c.id == stored[start].id))
    # 終わりを早める更新を先にして、途中で期間が重ならないようにする
    kept = sorted(
        stored.keys() & wanted.keys(),
        key=lambda start: _set_values(wanted[start])["valid_to"] > stored[start].valid_to,
    )
    for start in kept:
        new = _set_values(wanted[start])
        if any(getattr(stored[start], key) != value for key, value in new.items()):
            connection.execute(update(table).where(table.c.id == stored[start].id).values(**new))
        _sync_rows(connection, stored[start].id, wanted[start])
    for start in sorted(wanted.keys() - stored.keys()):
        set_id = str(uuid.uuid7())
        connection.execute(
            insert(table).values(
                id=set_id, rule_code=rule.code, valid_from=start, **_set_values(wanted[start])
            )
        )
        _sync_rows(connection, set_id, wanted[start])


def _sync_rows(connection: Connection, set_id: str, rule_set: RuleSet) -> None:
    table = TABLES.rule_row

    def key(values: dict[str, Any]) -> tuple[str, str, int]:
        return values["key1"], values["key2"], values["lower_amount"]

    wanted = sorted((row_values(r) for r in rule_set.rows), key=key)
    stored = [
        {name: value for name, value in row._mapping.items() if name != "set_id"}
        for row in connection.execute(select(table).where(table.c.set_id == set_id))
    ]
    if sorted(stored, key=key) == wanted:
        return
    connection.execute(delete(table).where(table.c.set_id == set_id))
    if wanted:
        connection.execute(insert(table), [{"set_id": set_id, **values} for values in wanted])
