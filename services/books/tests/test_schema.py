"""マイグレーションとテーブルの定義の一致、データベースの制約。"""

import sqlite3
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from books.store.schema import TRIGGERS, VIEWS, metadata
from conftest import Api
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


def _definitions(connection: Any) -> dict[str, list[str]]:
    """名前ごとの定義。テーブルの中の制約の順番は、違ってもよい。"""
    rows = connection.execute(
        text(
            "SELECT name, type, sql FROM sqlite_schema WHERE sql <> '' AND name <> 'alembic_version'"
        )
    )
    return {
        r.name: sorted(r.sql.replace(",", " ").split()) if r.type == "table" else r.sql.split()
        for r in rows
    }


def test_migrations_create_the_defined_schema(empty: Api) -> None:
    with empty.services.database.read() as c:
        assert compare_metadata(MigrationContext.configure(c), metadata) == []
        migrated = _definitions(c)
    fresh = create_engine("sqlite://")
    with fresh.begin() as c:
        metadata.create_all(c)
        for sql in (*VIEWS, *TRIGGERS):
            c.execute(text(sql))
        defined = _definitions(c)
    assert migrated == defined


def test_every_table_is_strict(empty: Api) -> None:
    with empty.services.database.read() as c:
        loose = c.execute(
            text(
                "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table' "
                "AND NOT strict AND name NOT IN ('alembic_version', 'sqlite_schema')"
            )
        ).scalars()
        assert list(loose) == []


POSTED = [
    "UPDATE journal_entry SET description = 'x'",
    "UPDATE journal_entry SET state = 'BUILDING'",
    "DELETE FROM journal_entry",
    "UPDATE journal_line SET amount = amount + 1",
    "DELETE FROM journal_line",
    "INSERT INTO journal_line (id, entry_id, line_no, side, account_code, amount) "
    "SELECT 'x', id, 9, 'DEBIT', 'cash', 1 FROM journal_entry",
    "UPDATE document SET object_key = 'x'",
    "DELETE FROM document",
    "UPDATE audit_log SET actor = 'x'",
    "DELETE FROM audit_log",
]


@pytest.mark.parametrize("sql", POSTED)
def test_fixed_rows_reject_direct_changes(api: Api, sql: str) -> None:
    partner = api.post("/partners", {"name": "架空商店"})
    document = api.document(
        b"%PDF-1.7 x", transaction_date="2026-04-10", amount=1, partner_id=partner["id"]
    )
    api.entry("supplies", "cash", 1000, "2026-04-10", document_ids=[document["id"]])
    connection = sqlite3.connect(api.settings.database_path)
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(sql)
    connection.close()


def _entry(connection: Any, lines: list[tuple[str, int]], day: str = "2026-04-10") -> None:
    connection.execute(
        text(
            "INSERT INTO journal_entry (id, year, entry_date, kind, description, state, actor) "
            "VALUES ('e', 2026, :day, 'NORMAL', '', 'BUILDING', 'ui')"
        ),
        {"day": day},
    )
    for no, (side, amount) in enumerate(lines):
        connection.execute(
            text(
                "INSERT INTO journal_line (id, entry_id, line_no, side, account_code, amount) "
                "VALUES (:id, 'e', :no, :side, 'cash', :amount)"
            ),
            {"id": str(no), "no": no, "side": side, "amount": amount},
        )
    connection.execute(
        text("UPDATE journal_entry SET state = 'POSTED', entry_no = 1, posted_at = 'x'")
    )


@pytest.mark.parametrize(
    ("lines", "day", "message"),
    [
        ([("DEBIT", 100), ("CREDIT", 99)], "2026-04-10", "entry_is_unbalanced"),
        ([], "2026-04-10", "entry_is_unbalanced"),
        ([("DEBIT", 100), ("CREDIT", 100)], "2025-12-31", "entry_date_is_out_of_year"),
        ([("DEBIT", 100), ("CREDIT", 100)], "2026-02-30", "entry_date_is_date"),
    ],
)
def test_database_checks_an_entry_when_posting(
    api: Api, lines: list[tuple[str, int]], day: str, message: str
) -> None:
    with pytest.raises(IntegrityError, match=message), api.services.database.write() as c:
        _entry(c, lines, day)


def test_closed_year_rejects_entries(api: Api) -> None:
    with api.services.database.write() as c:
        c.execute(text("UPDATE fiscal_year SET state = 'CLOSED'"))
    lines = [("DEBIT", 100), ("CREDIT", 100)]
    with pytest.raises(IntegrityError, match="year_is_closed"), api.services.database.write() as c:
        _entry(c, lines)
