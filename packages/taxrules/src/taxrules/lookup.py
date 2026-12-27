"""取り込んだ税マスタを、日付で引く。"""

from __future__ import annotations

from datetime import date

from arithmetic import Ratio, Rounding
from sqlalchemy import Connection, select

from taxrules.basis import Basis
from taxrules.codes import RuleCode
from taxrules.model import RuleMissingError, RuleRow, RuleSet
from taxrules.store import TABLES


def find[B: Basis](connection: Connection, code: RuleCode[B], on: B) -> RuleSet:
    """日付に当たる値を引く。無ければ RuleMissingError。"""
    found = find_optional(connection, code, on)
    if found is None:
        raise RuleMissingError(code.code, on.day)
    return found


def find_optional[B: Basis](connection: Connection, code: RuleCode[B], on: B) -> RuleSet | None:
    """期限のある制度を引く。期間の外なら None。取り込んでいない種類はエラーにする。"""
    code.check(on)
    rule = connection.execute(
        select(TABLES.rule).where(TABLES.rule.c.code == code.code)
    ).one_or_none()
    if rule is None:
        raise RuleMissingError(code.code, on.day)
    sets, rows = TABLES.rule_set, TABLES.rule_row
    day = on.day.isoformat()
    found = connection.execute(
        select(sets).where(
            sets.c.rule_code == code.code, sets.c.valid_from <= day, sets.c.valid_to >= day
        )
    ).one_or_none()
    if found is None:
        return None
    return RuleSet(
        code=code.code,
        valid_from=date.fromisoformat(found.valid_from),
        valid_to=date.fromisoformat(found.valid_to),
        source_title=found.source_title,
        source_url=found.source_url,
        rounding=Rounding(rule.rounding) if rule.rounding else None,
        rounding_unit=rule.rounding_unit,
        rows=tuple(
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
            for r in connection.execute(
                select(rows)
                .where(rows.c.set_id == found.id)
                .order_by(rows.c.key1, rows.c.key2, rows.c.lower_amount)
            )
        ),
        id=found.id,
    )
