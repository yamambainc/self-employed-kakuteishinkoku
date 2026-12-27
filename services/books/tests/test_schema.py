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


def assert_schema_is_defined(connection: Any) -> None:
    assert compare_metadata(MigrationContext.configure(connection), metadata) == []
    migrated = _definitions(connection)
    fresh = create_engine("sqlite://")
    with fresh.begin() as c:
        metadata.create_all(c)
        for sql in (*VIEWS, *TRIGGERS):
            c.execute(text(sql))
        defined = _definitions(c)
    assert migrated == defined


def test_migrations_create_the_defined_schema(empty: Api) -> None:
    with empty.services.database.read() as c:
        assert_schema_is_defined(c)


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
    # REPLACE による削除では、DELETE のトリガーが動かない
    "INSERT OR REPLACE INTO journal_entry (id, year, entry_date, kind, description, state, actor) "
    "SELECT id, year, entry_date, kind, 'x', 'BUILDING', actor FROM journal_entry",
    "UPDATE OR REPLACE journal_line SET id = (SELECT max(id) FROM journal_line)",
    "INSERT OR REPLACE INTO journal_line (id, entry_id, line_no, side, account_code, amount) "
    "SELECT 'x', entry_id, line_no, side, 'rent', 1 FROM journal_line",
    "INSERT OR REPLACE INTO audit_log SELECT id, table_name, row_id, action, NULL, NULL, 'x', "
    "occurred_at FROM audit_log",
    "INSERT OR REPLACE INTO document SELECT * FROM document",
    "INSERT OR REPLACE INTO source_line SELECT * FROM source_line",
    "INSERT OR REPLACE INTO transaction_posting SELECT * FROM transaction_posting",
    "INSERT OR REPLACE INTO account SELECT * FROM account",
    # 確定した帳簿の意味を変える変更
    "UPDATE account SET category = 'EXPENSE' WHERE code = 'cash'",
    "UPDATE tax_category SET treatment = 'EXEMPT', rate_kind = NULL",
    "UPDATE source_line SET identity_key = 'x'",
    "UPDATE source_line SET occurrence_no = 9",
    "UPDATE import_source SET ledger_account_code = 'cash'",
    "UPDATE import_source SET booking_started_on = '2026-06-01'",
    "INSERT OR REPLACE INTO audit_log (rowid, id, table_name, row_id, action, actor, occurred_at) "
    "SELECT rowid, 'x', 'x', 'x', 'VOID', 'x', 'x' FROM audit_log",
    "DELETE FROM source_line_origin",
    "DELETE FROM import_file",
    "UPDATE import_file SET period_to = '2026-05-31'",
    "UPDATE fiscal_year SET book_start_date = '2026-06-01'",
    "DELETE FROM fiscal_year_setting",
    "UPDATE fiscal_year_event SET actor = 'x'",
    "DELETE FROM fiscal_year_event",
    "DELETE FROM transaction_posting",
    "UPDATE transaction_posting SET transaction_id = 'x'",
    "DELETE FROM transaction_link",
    "DELETE FROM document_link",
]


@pytest.mark.parametrize("foreign_keys", ["ON", "OFF"])
@pytest.mark.parametrize("sql", POSTED)
def test_fixed_rows_reject_direct_changes(
    api: Api, source: Any, april: bytes, sql: str, foreign_keys: str
) -> None:
    api.upload(april)
    partner = api.post("/partners", {"name": "架空商店"})
    document = api.document(
        b"%PDF-1.7 x", transaction_date="2026-04-10", amount=1, partner_id=partner["id"]
    )
    target = api.get("/transactions")["items"][0]
    lines = [
        {"side": "DEBIT", "account_code": "supplies", "amount": target["amount"]},
        {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": target["amount"]},
    ]
    entry = {"entry_date": "2026-04-10", "lines": lines, "document_ids": [document["id"]]}
    api.post(f"/transactions/{target['id']}/posting", {"entry": entry})
    connection = sqlite3.connect(api.settings.database_path)
    connection.execute(f"PRAGMA foreign_keys = {foreign_keys}")
    connection.execute(
        "INSERT INTO fiscal_year_event (id, year, kind, actor, occurred_at) "
        "VALUES ('e', 2026, 'CLOSE', 'ui', 'x')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="_"):
        connection.execute(sql)
    connection.close()


def test_entry_number_cannot_be_taken_from_another_entry(api: Api) -> None:
    api.entry("supplies", "cash", 1, "2026-04-10")
    connection = sqlite3.connect(api.settings.database_path)
    connection.execute(
        "INSERT INTO journal_entry (id, year, entry_date, kind, description, state, actor) "
        "VALUES ('x', 2026, '2026-04-10', 'NORMAL', '', 'BUILDING', 'ui')"
    )
    connection.executemany(
        "INSERT INTO journal_line (id, entry_id, line_no, side, account_code, amount) "
        "VALUES (?, 'x', ?, ?, 'cash', 1)",
        [("a", 1, "DEBIT"), ("b", 2, "CREDIT")],
    )
    with pytest.raises(sqlite3.IntegrityError, match="journal_entry_already_exists"):
        connection.execute(
            "UPDATE OR REPLACE journal_entry SET state = 'POSTED', entry_no = 1, posted_at = 'x' "
            "WHERE id = 'x'"
        )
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
