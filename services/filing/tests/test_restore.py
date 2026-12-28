"""申告だけのバックアップと復元。決算とのずれは、復元の後の照合で分かる。"""

import shutil
from typing import Any

import pytest
from fastapi.testclient import TestClient
from filing.app import create_app
from filing.books_client import BooksClient
from filing.services import MIGRATIONS
from service_platform.restore import run


@pytest.fixture
def name(filled: Any) -> str:
    """申告の分だけのバックアップの名前。"""
    found: str = filled.post("/backups", {})["name"]
    # 決算の分は、同じ場所に無くてもよい。締めのバックアップが同じ秒なら、同じ名前になる
    shutil.rmtree(filled.settings.backup_dir / found / "books", ignore_errors=True)
    return found


def reopen(api: Any) -> Any:
    """サービスを起動し直した後のクライアント。"""
    client = TestClient(create_app(api.settings, api.store, BooksClient(api.transport)))
    client.__enter__()
    restored = type(api)(client, api.settings, api.store)
    restored.transport = api.transport
    return restored


def test_restore_command_returns_the_saved_state(
    filled: Any, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    filled.post("/filing-years", {"year": 2027})
    services = filled.services
    assert run(["list"], lambda: services, MIGRATIONS) == 0
    assert name in capsys.readouterr().out
    assert run(["check", name], lambda: services, MIGRATIONS) == 0
    assert run([], lambda: services, MIGRATIONS) == 2
    assert run(["check-pair", name], lambda: services, MIGRATIONS) == 2
    assert run(["restore", name], lambda: services, MIGRATIONS) == 0
    years = [y["year"] for y in filled.get("/filing-years")["items"]]
    assert years == [2026]

    # 壊れたバックアップは、検査の段階で止める
    file = filled.settings.backup_dir / name / "filing" / "database.sqlite"
    file.write_bytes(file.read_bytes() + b"x")
    assert run(["check", name], lambda: services, MIGRATIONS) == 1
    assert "今のデータは変えていません" in capsys.readouterr().err


def test_restored_filing_is_compared_with_the_books(filled: Any, books: Any, name: str) -> None:
    """申告だけを戻すと、決算が進んでいることが、照合で分かる。"""
    assert filled.status() == "UP_TO_DATE"
    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    books.entry("supplies", "ordinary_deposit", 1, "2026-06-01")
    books.close()
    filled.import_closing()
    filled.client.__exit__()
    assert run(["restore", name], lambda: filled.services, MIGRATIONS) == 0
    restored = reopen(filled)
    assert restored.status() == "NEWER_AVAILABLE"
    restored.client.__exit__()


def test_older_books_are_found_by_the_comparison(filled: Any, books: Any) -> None:
    """決算だけを、取り込んだ決算より前に戻したとき。"""
    from books.services import MIGRATIONS as BOOKS_MIGRATIONS

    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    old = books.post("/backups", {})["name"]
    books.entry("supplies", "ordinary_deposit", 1, "2026-06-01")
    books.close()
    filled.import_closing()
    assert filled.status() == "UP_TO_DATE"
    before = filled.get("/filing-years/2026/calculation")
    assert run(["restore", old], lambda: books.services, BOOKS_MIGRATIONS) == 0
    assert filled.status() == "NOT_FOUND"
    # 申告の内容は変わらない
    assert filled.get("/filing-years/2026/calculation") == before
