"""取り込み、トリガー、日付で引く処理を、SQLite の実物のファイルで確かめる。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from service_platform.database import Database
from sqlalchemy import Connection, MetaData, text
from sqlalchemy.exc import IntegrityError, OperationalError
from taxrules import (
    RULES,
    TRIGGERS,
    RuleBook,
    RuleCode,
    RuleMissingError,
    StoredRules,
    TaxYear,
    TransactionDate,
    codes,
    define_tables,
    find,
    find_optional,
    load,
    read_rules,
    store,
)
from taxrules.model import NO_END, Rule

ALL = list(RULES.values())
RATE = codes.TRANSITIONAL_CREDIT_RATIO


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "test.sqlite")
    metadata = MetaData()
    define_tables(metadata)
    with database.write() as c:
        metadata.create_all(c)
        for trigger in TRIGGERS:
            c.exec_driver_sql(trigger)
    yield database
    database.dispose()


def dump(c: Connection) -> list[Any]:
    names = ("tax_rule", "tax_rule_set", "tax_rule_row")
    return [c.execute(text(f"SELECT * FROM {n} ORDER BY 1, 2, 3, 4")).all() for n in names]


def test_every_value_survives_the_database(database: Database) -> None:
    with database.write() as c:
        load(c, ALL)
    book = RuleBook(read_rules())
    with database.read() as c:
        for rule in read_rules():
            code = RULES[rule.code]
            for rule_set in rule.sets:
                for day in (rule_set.valid_from, rule_set.valid_to):
                    on = code.basis.of(day)
                    found = find(c, code, on)
                    expected = book.find(code, on)
                    order = sorted(expected.rows, key=lambda r: (r.key1, r.key2, r.lower))
                    assert replace(found, id=None) == replace(expected, rows=tuple(order))


def test_period_boundaries(database: Database) -> None:
    """期間の初日と末日はその期間、前後の日は隣の期間か、値なしになる。"""
    one = timedelta(days=1)
    with database.write() as c:
        load(c, ALL)
        for rule in read_rules():
            code = RULES[rule.code]
            starts = {s.valid_from: s for s in rule.sets}
            ends = {s.valid_to: s for s in rule.sets}
            for s in rule.sets:
                before = find_optional(c, code, code.basis.of(s.valid_from - one))
                assert (before and before.valid_from) == (
                    ends[s.valid_from - one].valid_from if s.valid_from - one in ends else None
                )
                if s.valid_to != NO_END:
                    after = find_optional(c, code, code.basis.of(s.valid_to + one))
                    assert (after and after.valid_from) == (
                        s.valid_to + one if s.valid_to + one in starts else None
                    )


def test_reused_rules_follow_the_day(database: Database) -> None:
    """1 つを使い回しても、期間の境目の前後で、その日の値になる。"""
    with database.write() as c:
        load(c, ALL)
        rules = StoredRules(c)
        for rule in read_rules():
            code = RULES[rule.code]
            days = {s.valid_from for s in rule.sets} | {s.valid_to for s in rule.sets}
            days |= {s.valid_from - timedelta(days=1) for s in rule.sets}
            for day in (*sorted(days), *sorted(days, reverse=True)):
                on = code.basis.of(day)
                assert rules.find_optional(code, on) == find_optional(c, code, on)


def test_second_load_changes_nothing(database: Database) -> None:
    with database.write() as c:
        load(c, ALL)
        before = dump(c)
        changes = c.execute(text("SELECT total_changes()")).scalar_one()
        load(c, ALL)
        assert dump(c) == before
        assert c.execute(text("SELECT total_changes()")).scalar_one() == changes


def test_only_used_rules_are_loaded(database: Database) -> None:
    with database.write() as c:
        load(c, ALL)
        load(c, [RATE])
        assert c.execute(text("SELECT code FROM tax_rule")).scalars().all() == [RATE.code]
        with pytest.raises(RuleMissingError, match="basic_deduction"):
            find_optional(c, codes.BASIC_DEDUCTION, TaxYear(2026))


def test_missing_period_names_the_rule_and_the_day(database: Database) -> None:
    with database.write() as c:
        load(c, ALL)
        with pytest.raises(RuleMissingError, match=r"transitional_credit_ratio（2023-09-30）"):
            find(c, RATE, TransactionDate(date(2023, 9, 30)))


def changed(monkeypatch: pytest.MonkeyPatch, *sets: tuple[str, str]) -> None:
    """経過措置の定義を、指定した適用期間に差し替える。"""
    original = read_rules([RATE])[0]
    rule = replace(
        original,
        sets=tuple(
            replace(
                original.sets[0],
                valid_from=date.fromisoformat(start),
                valid_to=date.fromisoformat(end),
            )
            for start, end in sets
        ),
    )

    def fake(_codes: object) -> list[Rule]:
        return [rule]

    monkeypatch.setattr(store, "read_rules", fake)


def periods(c: Connection) -> dict[str, tuple[str, str]]:
    rows = c.execute(text("SELECT valid_from, valid_to, id FROM tax_rule_set"))
    return {start: (end, set_id) for start, end, set_id in rows}


def test_id_is_kept_when_periods_move(database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    with database.write() as c:
        changed(monkeypatch, ("2025-01-01", "2026-12-31"), ("2027-01-01", "9999-12-31"))
        load(c, [RATE])
        before = periods(c)
        # 1 つ目を縮め、間に足し、2 つ目を縮めて、後ろに足す
        changed(
            monkeypatch,
            ("2025-01-01", "2025-12-31"),
            ("2026-01-01", "2026-12-31"),
            ("2027-01-01", "2027-12-31"),
            ("2028-01-01", "9999-12-31"),
        )
        load(c, [RATE])
        after = periods(c)
        assert len(after) == 4
        for start in before:
            assert after[start][1] == before[start][1]
        # 元の期間に戻す
        changed(monkeypatch, ("2025-01-01", "2026-12-31"), ("2027-01-01", "9999-12-31"))
        load(c, [RATE])
        assert periods(c) == before


def test_referenced_period_cannot_disappear(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    with database.write() as c:
        load(c, [RATE])
        c.exec_driver_sql("CREATE TABLE line (set_id TEXT REFERENCES tax_rule_set(id)) STRICT")
        c.exec_driver_sql("INSERT INTO line SELECT id FROM tax_rule_set")
    changed(monkeypatch, ("2025-01-01", "2026-12-31"))
    with pytest.raises(IntegrityError), database.write() as c:
        load(c, [RATE])
    with database.read() as c:
        assert len(periods(c)) == 5


def insert_set(c: Connection, set_id: str, start: str, end: str) -> None:
    c.execute(
        text("INSERT INTO tax_rule_set VALUES (:i, 'transitional_credit_ratio', :s, :e, 't', 'u')"),
        {"i": set_id, "s": start, "e": end},
    )


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2022-01-01", "2023-10-01"),  # 初日だけ重なる
        ("2024-01-01", "2024-01-31"),  # 中に入る
        ("2031-10-01", "9999-12-31"),  # 同じ
        ("2000-01-01", "9999-12-31"),  # 含む
    ],
)
def test_overlap_is_rejected_on_insert(database: Database, start: str, end: str) -> None:
    with database.write() as c:
        load(c, [RATE])
    with pytest.raises(IntegrityError, match="overlapping"), database.write() as c:
        insert_set(c, "x", start, end)


def test_adjacent_period_is_accepted_and_update_is_checked(database: Database) -> None:
    with database.write() as c:
        load(c, [RATE])
        insert_set(c, "x", "2022-01-01", "2023-09-30")
    with pytest.raises(IntegrityError, match="overlapping"), database.write() as c:
        c.exec_driver_sql("UPDATE tax_rule_set SET valid_to = '2023-10-01' WHERE id = 'x'")
    with database.write() as c:
        c.exec_driver_sql("UPDATE tax_rule_set SET valid_to = '2023-09-29' WHERE id = 'x'")


@pytest.mark.parametrize(
    ("start", "end"),
    [("2022-02-30", "2022-12-31"), ("2022-1-1", "2022-12-31"), ("2022-12-31", "2022-01-01")],
)
def test_invalid_period_is_rejected(database: Database, start: str, end: str) -> None:
    with database.write() as c:
        load(c, [RATE])
    with pytest.raises((IntegrityError, OperationalError)), database.write() as c:
        insert_set(c, "x", start, end)


def test_wrong_kind_of_date_is_rejected(database: Database) -> None:
    wrong: Any = TaxYear(2026)
    with database.write() as c:
        load(c, [RATE])
        with pytest.raises(TypeError, match="TransactionDate"):
            find(c, RATE, wrong)


def test_every_yaml_has_a_code() -> None:
    folder = Path(store.__file__).parent / "rules"
    assert {path.stem for path in folder.glob("*.yaml")} == set(RULES)
    assert all(isinstance(code, RuleCode) for code in RULES.values())
