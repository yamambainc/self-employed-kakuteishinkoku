"""前の版で作った帳簿が、内容を変えずに新しい版へ移ること。"""

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app
from books.settings import Settings
from books.store.schema import TRIGGERS, VIEWS, metadata
from conftest import Api, MemoryStore, assert_schema_is_defined
from fastapi.testclient import TestClient

FIXTURES = Path(__file__).parent / "fixtures"
# 起動のたびに、アプリが足りない行を足すテーブル
MASTERS = {"alembic_version", "account", "tax_category", "tax_rule", "tax_rule_set", "tax_rule_row"}


def _rows(path: Path) -> dict[str, list[dict[str, Any]]]:
    with sqlite3.connect(path) as c:
        c.row_factory = sqlite3.Row
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")]
        return {n: [dict(r) for r in c.execute(f'SELECT * FROM "{n}"')] for n in names}


@pytest.mark.parametrize(
    ("name", "transactions", "year"), [("stage1.sql", 11, 2026), ("stage2.sql", 0, 2027)]
)
def test_books_of_an_old_version_are_kept(
    settings: Settings, name: str, transactions: int, year: int
) -> None:
    settings.database_path.parent.mkdir(parents=True)
    with sqlite3.connect(settings.database_path) as c:
        c.executescript((FIXTURES / name).read_text(encoding="utf8"))
    before = _rows(settings.database_path)
    store = MemoryStore()
    store.objects = {r["object_key"]: b"" for r in before["document"]}
    with TestClient(create_app(settings, store)) as client:
        api = Api(client, settings, store)
        with api.services.database.read() as connection:
            assert_schema_is_defined(connection, metadata, [*VIEWS, *TRIGGERS])
        assert api.services.problems == {}
        names = {a["code"]: a["name"] for a in api.get("/accounts")["items"]}
        assert names["interim_tax_asset"] == "仮払金（中間納付）"
        # 移した後の帳簿を読み、続きを登録できる
        assert api.get("/transactions")["total"] == transactions
        entry = {
            "entry_date": f"{year}-06-01",
            "lines": [
                {"side": "DEBIT", "account_code": "supplies", "amount": 1000},
                {"side": "CREDIT", "account_code": "cash", "amount": 1000},
            ],
        }
        api.post("/journal-entries", entry, headers={"Idempotency-Key": "after-migration"})
    after = _rows(settings.database_path)
    for table, rows in before.items():
        if table in MASTERS:
            continue
        kept = after[table][: len(rows)]
        assert [
            {k: v for k, v in new.items() if k in old} for new, old in zip(kept, rows, strict=True)
        ] == rows
    # 今の版と同じなら、移行の前のバックアップは取らない
    is_moved = before["alembic_version"] != after["alembic_version"]
    backups = list(settings.backup_dir.iterdir()) if settings.backup_dir.exists() else []
    assert any("before-migration" in p.name for p in backups) == is_moved
