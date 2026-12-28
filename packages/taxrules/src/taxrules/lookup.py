"""取り込んだ税マスタを、日付で引く。"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from arithmetic import Ratio, Rounding
from sqlalchemy import ColumnElement, Connection, Row, select, true

from taxrules.basis import Basis
from taxrules.codes import RuleCode
from taxrules.model import Rule, RuleMissingError, RuleRow, RuleSet
from taxrules.store import TABLES


class StoredRules:
    """取り込んだ税マスタ。種類ごとに 1 回だけ読む。

    税マスタは起動のときだけ変わるので、1 つのトランザクションの間は、同じものを使い回せる。
    """

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self._rules: dict[str, Rule] = {}

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet:
        """日付に当たる値を引く。無ければ RuleMissingError。"""
        found = self.find_optional(code, on)
        if found is None:
            raise RuleMissingError(code.code, on.day)
        return found

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None:
        """期限のある制度を引く。期間の外なら None。取り込んでいない種類はエラーにする。"""
        code.check(on)
        if code.code not in self._rules:
            for rule in _load(self._connection, TABLES.rule.c.code == code.code):
                self._rules[rule.code] = rule
        if code.code not in self._rules:
            raise RuleMissingError(code.code, on.day)
        return self._rules[code.code].on(on.day)


def find[B: Basis](connection: Connection, code: RuleCode[B], on: B) -> RuleSet:
    """1 回だけ引くときに使う。くり返し引くときは、StoredRules を使い回す。"""
    return StoredRules(connection).find(code, on)


def find_optional[B: Basis](connection: Connection, code: RuleCode[B], on: B) -> RuleSet | None:
    return StoredRules(connection).find_optional(code, on)


def list_rules(connection: Connection) -> list[Rule]:
    """取り込んである種類と、そのすべての適用期間。種類の名前の順に返す。"""
    return _load(connection, true())


def _load(connection: Connection, where: ColumnElement[bool]) -> list[Rule]:
    rules, sets, rows = TABLES.rule, TABLES.rule_set, TABLES.rule_row
    values: dict[str, list[RuleRow]] = defaultdict(list)
    for r in connection.execute(
        select(rows)
        .join(sets, sets.c.id == rows.c.set_id)
        .join(rules, rules.c.code == sets.c.rule_code)
        .where(where)
        .order_by(rows.c.set_id, rows.c.key1, rows.c.key2, rows.c.lower_amount)
    ):
        values[r.set_id].append(
            RuleRow(
                key1=r.key1,
                key2=r.key2,
                lower=r.lower_amount,
                upper=r.upper_amount,
                amount=r.amount,
                ratio=None if r.rate_num is None else Ratio(r.rate_num, r.rate_den),
                offset=r.offset_amount,
                pre_divisor=r.pre_divisor,
                pre_unit=r.pre_unit,
            )
        )
    found: dict[str, list[Row[Any]]] = defaultdict(list)
    for r in connection.execute(
        select(sets)
        .join(rules, rules.c.code == sets.c.rule_code)
        .where(where)
        .order_by(sets.c.valid_from)
    ):
        found[r.rule_code].append(r)
    return [
        Rule(
            code=rule.code,
            name=rule.name,
            date_basis=rule.date_basis,
            rounding=Rounding(rule.rounding) if rule.rounding else None,
            rounding_unit=rule.rounding_unit,
            sets=tuple(_rule_set(rule, x, values[x.id]) for x in found[rule.code]),
        )
        for rule in connection.execute(select(rules).where(where).order_by(rules.c.name))
    ]


def _rule_set(rule: Row[Any], found: Row[Any], rows: list[RuleRow]) -> RuleSet:
    return RuleSet(
        code=rule.code,
        valid_from=date.fromisoformat(found.valid_from),
        valid_to=date.fromisoformat(found.valid_to),
        source_title=found.source_title,
        source_url=found.source_url,
        rounding=Rounding(rule.rounding) if rule.rounding else None,
        rounding_unit=rule.rounding_unit,
        rows=tuple(rows),
        id=found.id,
    )
