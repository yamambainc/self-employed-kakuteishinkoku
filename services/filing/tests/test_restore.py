"""2 つのサービスの組のバックアップと、復元の前の検査。"""

from typing import Any

import pytest
from filing import restore as command
from service_platform.migration import known_revisions
from service_platform.restore import run


@pytest.fixture
def pair(filled: Any, books: Any) -> str:
    """申告を先に、決算を後に取ったバックアップの名前。"""
    name = "20270301-090000"
    filled.post("/backups", {"name": name})
    books.post("/backups", {"name": name})
    return name


def check(api: Any, name: str) -> list[int]:
    root = api.settings.backup_dir / name
    return command.missing_closings(
        root / "filing" / "database.sqlite", root / "books" / "database.sqlite"
    )


def test_pair_contains_the_imported_closing(filled: Any, pair: str) -> None:
    assert check(filled, pair) == []


def test_older_books_are_found(filled: Any, books: Any) -> None:
    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    books.entry("supplies", "ordinary_deposit", 1, "2026-06-01")
    old = "20270301-080000"
    books.post("/backups", {"name": old})
    books.close()
    filled.import_closing()
    filled.post("/backups", {"name": old})
    assert check(filled, old) == [2026]


def test_restore_command_returns_the_saved_state(
    filled: Any, pair: str, capsys: pytest.CaptureFixture[str]
) -> None:
    filled.post("/filing-years", {"year": 2027})
    services = filled.services
    migrations = command.MIGRATIONS
    assert run(["list"], lambda: services, migrations) == 0
    assert pair in capsys.readouterr().out
    assert run(["check", pair], lambda: services, migrations) == 0
    assert run([], lambda: services, migrations) == 2
    assert run(["restore", pair], lambda: services, migrations) == 0
    years = [y["year"] for y in filled.get("/filing-years")["items"]]
    assert years == [2026]

    # 壊れたバックアップは、検査の段階で止める
    file = filled.settings.backup_dir / pair / "filing" / "database.sqlite"
    file.write_bytes(file.read_bytes() + b"x")
    assert run(["check", pair], lambda: services, migrations) == 1
    assert "今のデータは変えていません" in capsys.readouterr().err
    assert known_revisions(migrations)
