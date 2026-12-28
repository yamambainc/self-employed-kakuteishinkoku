import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app
from books.services import MIGRATIONS
from books.settings import Settings
from conftest import SETTINGS, Api, MemoryStore
from fastapi.testclient import TestClient
from service_platform import backup
from service_platform.backup import BackupError
from service_platform.clock import now_utc
from service_platform.migration import known_revisions
from service_platform.objectstore import ObjectStore

PDF = b"%PDF-1.7 fictional"


def _snapshot(api: Api) -> Any:
    return api.get("/journal-entries")["items"], api.get("/documents")["items"]


def _restore(api: Api, name: str, store: ObjectStore) -> Any:
    return api.services.backups.restore(
        name, api.settings.database_path, store, known_revisions=known_revisions(MIGRATIONS)
    )


def test_backup_and_restore_return_the_same_books(api: Api, settings: Settings) -> None:
    document = api.document(PDF, kind="OTHER")
    api.entry("supplies", "cash", 1000, "2026-04-10", document_ids=[document["id"]])
    before = _snapshot(api)
    backup = api.post("/backups", {})
    assert backup["has_objects"]
    assert backup["problems"] == []
    api.entry("utilities", "cash", 5000, "2026-04-11")
    api.client.__exit__()

    empty_store = MemoryStore()
    saved = _restore(api, backup["name"], empty_store)
    assert saved.name.endswith("-before-restore")
    assert list(empty_store.objects.values()) == [PDF]
    with TestClient(create_app(settings, empty_store)) as client:
        restored = Api(client, settings, empty_store)
        assert _snapshot(restored) == before
        # 退避したデータベースからも戻せる
        assert [b["has_objects"] for b in restored.get("/backups")["items"]] == [False, True]
        client.__exit__()
        _restore(restored, saved.name, empty_store)
    with TestClient(create_app(settings, empty_store)) as client:
        assert Api(client, settings, empty_store).get("/journal-entries")["total"] == 2


@pytest.mark.parametrize("target", ["database.sqlite", "objects"])
def test_damaged_backup_changes_nothing(api: Api, target: str) -> None:
    api.document(PDF, kind="OTHER")
    name = api.post("/backups", {})["name"]
    path = api.settings.backup_dir / name / "books" / target
    file = path if path.is_file() else next(p for p in path.rglob("*") if p.is_file())
    file.write_bytes(file.read_bytes() + b"x")
    before = api.settings.database_path.read_bytes()
    with pytest.raises(BackupError):
        _restore(api, name, api.store)
    assert api.settings.database_path.read_bytes() == before
    assert len(api.get("/backups")["items"]) == 1


def test_unchanged_files_are_hard_links(api: Api) -> None:
    api.document(PDF, kind="OTHER")
    root = api.settings.backup_dir
    for name in ("20260101-000000", "20260102-000000"):
        api.post("/backups", {"name": name})
    files = [p for p in root.rglob("objects/**/*") if p.is_file()]
    assert len(files) == 2
    assert files[0].stat().st_ino == files[1].stat().st_ino
    assert api.post("/backups", {"name": "20260102-000000"}, 409)["code"] == "backup_failed"


def test_failed_backup_leaves_nothing(api: Api, store: MemoryStore) -> None:
    api.document(PDF, kind="OTHER")
    store.objects.clear()
    assert api.post("/backups", {}, 409)["code"] == "backup_failed"
    store.is_down = True
    assert api.post("/backups", {}, 503)["code"] == "object_store_unavailable"
    assert list(api.settings.backup_dir.iterdir()) == []


@pytest.mark.parametrize("name", ["../x", "20260101-000000/..", "latest"])
def test_backup_name_cannot_leave_the_directory(api: Api, name: str) -> None:
    with pytest.raises(BackupError):
        _restore(api, name, api.store)


def test_newer_backup_is_rejected(api: Api) -> None:
    name = api.post("/backups", {})["name"]
    path = api.settings.backup_dir / name / "books" / "manifest.json"
    manifest = json.loads(path.read_text())
    path.write_text(json.dumps({**manifest, "schema_revision": "9999"}))
    with pytest.raises(BackupError, match="新しい版"):
        _restore(api, name, api.store)


def test_backup_is_dated_before_the_copy(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """写している間に締めたら、締めた後のバックアップとは数えない。"""
    during: list[str] = []
    copy = backup._vacuum_into

    def slow(database: Path, target: Path) -> None:
        copy(database, target)
        during.append(now_utc())

    monkeypatch.setattr(backup, "_vacuum_into", slow)
    assert api.post("/backups", {})["created_at"] < during[0]


def test_unknown_format_is_rejected(api: Api) -> None:
    name = api.post("/backups", {})["name"]
    path = api.settings.backup_dir / name / "books" / "manifest.json"
    manifest = json.loads(path.read_text())
    assert manifest["format"] == 1
    path.write_text(json.dumps({"format": 2, "service": "books"}))
    # 項目が違っても、一覧は読める
    assert api.get("/backups")["items"] == []
    with pytest.raises(BackupError, match="新しい版"):
        _restore(api, name, api.store)
    path.write_text(json.dumps({**manifest, "service": "filing"}))
    with pytest.raises(BackupError, match="このサービスの"):
        _restore(api, name, api.store)


def test_startup_reports_broken_data(settings: Settings, store: MemoryStore, api: Api) -> None:
    assert api.get("/health")["problems"] == []
    api.client.__exit__()
    connection = sqlite3.connect(settings.database_path)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute(
        "INSERT INTO partner_alias (id, partner_id, alias, alias_norm) VALUES ('a', 'b', 'c', 'd')"
    )
    connection.commit()
    connection.close()
    with TestClient(create_app(settings, store)) as client:
        problems = Api(client, settings, store).get("/health")["problems"]
    assert problems == [{"code": "broken_reference", "count": 1}]


@pytest.mark.objectstore
def test_real_object_store_keeps_files(gateway: str, tmp_path: Path, april: bytes) -> None:
    settings = Settings(
        tmp_path / "books.sqlite",
        tmp_path / "backup",
        gateway,
        "books",
        "test-access",
        "test-secret",
    )
    with TestClient(create_app(settings)) as client:
        api = Api(client, settings, client.app.state.services.store)  # type: ignore[attr-defined]
        api.post(
            "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
        )
        created = api.document(PDF, kind="OTHER")
        api.document(PDF, kind="OTHER")
        path = f"/api/books/v1/documents/{created['id']}/content"
        assert client.get(path).content == PDF
        assert len(api.store.keys()) == 1
        name = api.post("/backups", {})["name"]
        assert api.get("/health")["problems"] == []
        with pytest.raises(FileNotFoundError):
            api.store.read("documents/none")
        _restore(api, name, api.store)
