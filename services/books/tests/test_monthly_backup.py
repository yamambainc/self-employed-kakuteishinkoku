"""毎月の自動のバックアップ。"""

import json
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app
from books.settings import Settings
from conftest import Api, MemoryStore
from fastapi.testclient import TestClient
from service_platform import backup, monthly

PDF = b"%PDF-1.7 fictional"
MONTHLY = "/backups/monthly"


def _names(api: Api) -> list[str]:
    return [b["name"] for b in api.get("/backups")["items"]]


def _wait(api: Api, state: str) -> Any:
    for _ in range(200):
        status = api.get(MONTHLY)
        if status["state"] == state:
            return status
        time.sleep(0.02)
    raise AssertionError(status)


def test_startup_takes_the_backup_of_this_month_once(
    api: Api, settings: Settings, store: MemoryStore
) -> None:
    api.document(PDF, kind="OTHER")
    api.client.__exit__()
    for _ in range(2):
        with TestClient(create_app(settings, store, is_scheduled=True)) as client:
            started = Api(client, settings, store)
            month = _wait(started, "DONE")["month"]
            [taken] = started.get("/backups")["items"]
    assert taken["name"].startswith(month.replace("-", ""))
    assert taken["name"].endswith("-monthly")
    assert taken["has_objects"]


def test_status_while_taking(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    during: list[str] = []
    copy = backup.vacuum_into

    def slow(database: Path, target: Path) -> None:
        during.append(api.get(MONTHLY)["state"])
        copy(database, target)

    monkeypatch.setattr(backup, "vacuum_into", slow)
    assert api.post(MONTHLY)["state"] == "DONE"
    assert during == ["RUNNING"]


def test_books_without_a_year_are_not_taken(empty: Api) -> None:
    assert empty.post(MONTHLY)["state"] == "WAITING"
    assert _names(empty) == []


def test_next_month_takes_another(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    now = "20270131-235959"
    monkeypatch.setattr(backup, "new_name", lambda suffix="": f"{now}-{suffix}".rstrip("-"))
    assert api.post(MONTHLY) == {
        "month": "2027-01",
        "state": "DONE",
        "reason": None,
        "excluded_count": 0,
    }
    now = "20270401-000000"
    # 止まっていた 2 月と 3 月の分は取らない
    assert api.get(MONTHLY) == {
        "month": "2027-04",
        "state": "WAITING",
        "reason": None,
        "excluded_count": 0,
    }
    api.post(MONTHLY)
    assert _names(api) == ["20270401-000000-monthly", "20270131-235959-monthly"]


def test_other_backups_are_not_the_one_of_this_month(api: Api) -> None:
    api.post("/backups", {})
    assert api.get(MONTHLY)["state"] == "WAITING"
    assert api.post(MONTHLY)["state"] == "DONE"
    [name] = [n for n in _names(api) if n.endswith("-monthly")]
    manifest = api.settings.backup_dir / name / "books" / "manifest.json"
    # ZIP から戻した、データベースだけのもの
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "has_objects": False}))
    assert api.get(MONTHLY)["state"] == "WAITING"


def test_failure_is_kept_until_it_is_taken(api: Api, store: MemoryStore) -> None:
    api.document(PDF, kind="OTHER")
    store.is_down = True
    failed = api.post(MONTHLY)
    assert (failed["state"], failed["reason"]) == ("FAILED", "証憑の保管場所に接続できません")
    assert api.get(MONTHLY) == failed
    assert list(api.settings.backup_dir.iterdir()) == []
    store.is_down = False
    assert api.post(MONTHLY)["state"] == "DONE"
    # 置き場から消えたら、済みとしない
    shutil.rmtree(api.settings.backup_dir)
    assert api.get(MONTHLY)["state"] == "WAITING"


def test_startup_failure_is_retried(
    api: Api, settings: Settings, store: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """証憑の保管場所の起動が遅れても、人が操作せずに取れる。"""
    api.document(PDF, kind="OTHER")
    api.client.__exit__()
    monkeypatch.setattr(monthly, "RETRY_SECONDS", 0.05)
    store.is_down = True
    with TestClient(create_app(settings, store, is_scheduled=True)) as client:
        started = Api(client, settings, store)
        _wait(started, "FAILED")
        store.is_down = False
        _wait(started, "DONE")


def _sqlite_error(code: int) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError("5500")
    error.sqlite_errorcode = code
    return error


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (PermissionError(), "空き容量と権限"),
        (_sqlite_error(sqlite3.SQLITE_FULL), "空き容量と権限"),
        (_sqlite_error(sqlite3.SQLITE_BUSY), "予期しない"),
        (ValueError("5500"), "予期しない"),
    ],
)
def test_failure_reason_does_not_show_values(
    api: Api, monkeypatch: pytest.MonkeyPatch, error: Exception, reason: str
) -> None:
    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr(backup, "vacuum_into", fail)
    shown = api.post(MONTHLY)["reason"]
    assert reason in shown
    assert "5500" not in shown


def test_damaged_one_is_taken_again(api: Api) -> None:
    api.post(MONTHLY)
    [name] = _names(api)
    (api.settings.backup_dir / name / "books" / "manifest.json").write_text("")
    assert api.get(MONTHLY)["state"] == "WAITING"
    assert _names(api) == []
    assert api.post(MONTHLY)["state"] == "DONE"


def test_startup_removes_unfinished_copies(
    api: Api, settings: Settings, store: MemoryStore, tmp_path: Path
) -> None:
    api.client.__exit__()
    left = tmp_path / "backup" / "20260101-000000-monthly"
    other = tmp_path / "backup" / "20260102-000000" / ".filing.partial"
    for path in (left / ".books.partial" / "objects", other):
        path.mkdir(parents=True)
    with TestClient(create_app(settings, store)):
        assert not left.exists()
        # 相手のサービスが写しているものには触らない
        assert other.exists()
