"""マイグレーションとテーブルの定義の一致、データベースの制約。"""

import sqlite3
from typing import Any

import pytest
from conftest import assert_schema_is_defined
from filing.store.schema import TRIGGERS, VIEWS, metadata
from sqlalchemy import text

FIXED = [
    "UPDATE closing_import SET content = x'00'",
    "DELETE FROM closing_import",
    "INSERT OR REPLACE INTO closing_import SELECT * FROM closing_import",
    "UPDATE filing_year SET year = 2030",
    "UPDATE filing_year SET active_import_id = 'missing'",
    "DELETE FROM filing_year",
    "UPDATE filing_year_confirmation SET answer = 'NONE'",
    "DELETE FROM filing_year_confirmation",
    # 試算では確定できず、計算も固定できない
    "UPDATE filing_year SET state = 'FINALIZED'",
    "INSERT INTO calculation_run (id, year, closing_import_id, input_hash, input_json, "
    "result_json, created_at, actor) SELECT 'x', year, id, '', '', '', '', 'ui' FROM closing_import",
    "INSERT INTO loss_carryover (id, origin_year, kind, origin_return_type, amount, source, "
    "created_at, actor) VALUES ('x', 2025, 'NET_LOSS', 'BLUE', 0, 'ENTERED', '', 'ui')",
]


def test_migrations_create_the_defined_schema(empty: Any) -> None:
    with empty.services.database.read() as c:
        assert_schema_is_defined(c, metadata, [*VIEWS, *TRIGGERS])
        loose = c.execute(
            text(
                "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table' "
                "AND NOT strict AND name NOT IN ('alembic_version', 'sqlite_schema')"
            )
        ).scalars()
        assert list(loose) == []


@pytest.mark.parametrize("sql", FIXED)
def test_fixed_rows_reject_direct_changes(api: Any, sql: str) -> None:
    api.import_closing("TRIAL")
    api.post("/filing-years/2026/confirmations", {"code": "UNSUPPORTED_INCOME", "answer": "EXISTS"})
    connection = sqlite3.connect(api.settings.database_path)
    with pytest.raises(sqlite3.IntegrityError, match="_"):
        connection.execute(sql)
    connection.close()


def test_finalized_year_rejects_changes(api: Any, books: Any) -> None:
    books.answer_all()
    books.close()
    api.import_closing()
    api.post("/filing-years", {"year": 2027})
    connection = sqlite3.connect(api.settings.database_path)
    connection.execute("UPDATE filing_year SET state = 'FINALIZED' WHERE year = 2026")
    connection.commit()
    for sql in (
        "UPDATE filing_year_setting SET electronic_books = 'SUPERIOR' WHERE year = 2026",
        "INSERT INTO filing_year_income_kind VALUES (2026, 'SALARY')",
        "INSERT INTO filing_input VALUES ('x', 2026, 'FAMILY', '{}', '', 'ui')",
        "UPDATE filing_year SET active_import_id = NULL WHERE year = 2026",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="filing_is_finalized"):
            connection.execute(sql)
    # 確定した年分へ移す変更も拒否する
    connection.execute("INSERT INTO filing_input VALUES ('y', 2027, 'FAMILY', '{}', '', 'ui')")
    with pytest.raises(sqlite3.IntegrityError, match="filing_is_finalized"):
        connection.execute("UPDATE filing_input SET year = 2026")
    connection.close()
    assert api.put("/filing-years/2026/settings", {}, 409)["code"] == "filing_finalized"
    # 確定した記録の無い確定は、整合の検査で見つける
    assert "finalized_without_run" in api.services.inspect()
