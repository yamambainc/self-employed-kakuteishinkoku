"""壊れた証憑があるときの、バックアップと直し方。"""

import hashlib
import io
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from books.services import MIGRATIONS
from conftest import Api, MemoryStore
from service_platform.backup import BackupDirectory
from service_platform.objectstore import ObjectStoreUnavailable
from service_platform.restore import run
from sqlalchemy import text

BROKEN = "/backups/broken-documents"


def _pdf(name: str) -> bytes:
    return f"%PDF-1.7 fictional {name}".encode()


def _key(name: str) -> str:
    sha256 = hashlib.sha256(_pdf(name)).hexdigest()
    return f"documents/{sha256[:2]}/{sha256}"


def _document(api: Api, text: str) -> str:
    found: str = api.document(_pdf(text), kind="OTHER", file_name=f"{text}.pdf")["id"]
    return found


def _manifest(api: Api, name: str) -> Any:
    return json.loads((api.settings.backup_dir / name / "books" / "manifest.json").read_text())


def _repair(api: Api, content: bytes, expect: int | None = None) -> Any:
    return api.call("POST", BROKEN, expect, files={"file": ("a.pdf", content)})


def _replace(path: Path, content: bytes) -> None:
    """ハードリンクの相手を変えずに、このファイルだけを変える。"""
    path.unlink()
    path.write_bytes(content)


def test_backup_is_taken_without_broken_documents(api: Api, store: MemoryStore) -> None:
    a, b, _ = (_document(api, t) for t in "abc")
    del store.objects[_key("a")]
    store.objects[_key("b")] += b"x"
    assert api.post("/backups/monthly")["state"] == "DONE"
    assert api.get("/backups/monthly")["excluded_count"] == 2
    [taken] = api.get("/backups")["items"]
    assert taken["excluded_count"] == 2
    manifest = _manifest(api, taken["name"])
    # 前の版のツールは、この版を断る
    assert manifest["format"] == 2
    assert manifest["excluded"] == [
        {"object_key": _key("a"), "reason": "MISSING", "document_ids": [a]},
        {"object_key": _key("b"), "reason": "DAMAGED", "document_ids": [b]},
    ]
    assert set(manifest["files"]) == {"database.sqlite", f"objects/{_key('c')}"}
    items = api.get(BROKEN)["items"]
    assert [(x["file_name"], x["reason"]) for x in items] == [
        ("a.pdf", "MISSING"),
        ("b.pdf", "DAMAGED"),
    ]


def test_file_is_taken_from_an_older_backup_and_repaired(
    api: Api, store: MemoryStore, caplog: pytest.LogCaptureFixture
) -> None:
    ids = {t: _document(api, t) for t in "ab"}
    names = ("20260101-000000", "20260102-000000")
    for name in names:
        api.post("/backups", {"name": name})
    # 最後のバックアップと保管場所の両方が壊れている
    for name in "ab":
        _replace(api.settings.backup_dir / names[1] / "books" / "objects" / _key(name), b"x")
    del store.objects[_key("a")]
    store.objects[_key("b")] = b"x"
    with caplog.at_level(logging.WARNING):
        made = api.post("/backups", {"name": "20260103-000000"})
    assert made["excluded_count"] == 0
    assert _manifest(api, made["name"])["format"] == 1
    assert {store.objects[_key(t)] for t in "ab"} == {_pdf("a"), _pdf("b")}
    assert all(id_ in caplog.text for id_ in ids.values())
    assert "a.pdf" not in caplog.text
    # 直した後の状態で、検査の結果を決める
    assert made["problems"] == api.get("/health")["problems"] == []
    assert api.get(BROKEN)["items"] == []


def test_file_missing_from_the_store_returns_from_the_last_backup(
    api: Api, store: MemoryStore, caplog: pytest.LogCaptureFixture
) -> None:
    document = _document(api, "a")
    api.post("/backups", {"name": "20260101-000000"})
    del store.objects[_key("a")]
    assert api.services.inspect() == {"missing_document_file": 1}
    with caplog.at_level(logging.WARNING):
        made = api.post("/backups", {"name": "20260102-000000"})
    # 検査の結果は、直した後のもの
    assert (made["excluded_count"], made["problems"]) == (0, [])
    assert api.get("/health")["problems"] == []
    assert store.objects[_key("a")] == _pdf("a")
    assert document in caplog.text


def test_unchanged_documents_are_backed_up_while_the_store_is_stopped(
    api: Api, store: MemoryStore
) -> None:
    _document(api, "a")
    api.post("/backups", {"name": "20260101-000000"})
    store.is_down = True
    assert api.post("/backups", {"name": "20260102-000000"})["excluded_count"] == 0


def test_automatic_repair_ends_the_lost_record(
    api: Api, store: MemoryStore, tmp_path: Path
) -> None:
    broken = _document(api, "a")
    api.post("/backups", {"name": "20260101-000000"})
    moved = tmp_path / "moved"
    root = api.settings.backup_dir
    (root / "20260101-000000").rename(moved)
    del store.objects[_key("a")]
    _lost(api, broken)
    moved.rename(root / "20260101-000000")
    made = api.post("/backups/monthly")
    assert (made["state"], made["excluded_count"]) == ("DONE", 0)
    assert api.get("/documents")["items"][0]["file_lost_at"] is None


def test_monthly_backup_reads_the_whole_store_and_repairs_it(
    api: Api, store: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in "ab":
        _document(api, name)
    api.post("/backups", {"name": "20260101-000000"})
    store.objects[_key("a")] = b"x"
    read: list[str] = []
    original = store.read

    def watch(key: str) -> Any:
        read.append(key)
        return original(key)

    monkeypatch.setattr(store, "read", watch)
    # 手動などのバックアップでは、前と同じ証憑を読まない
    api.post("/backups", {"name": "20260102-000000"})
    assert read == []
    assert api.post("/backups/monthly")["excluded_count"] == 0
    assert set(read) == {_key("a"), _key("b")}
    assert store.objects[_key("a")] == _pdf("a")


@pytest.mark.parametrize("broken", [None, b"x"])
def test_export_repairs_from_a_backup_before_asking(
    api: Api, store: MemoryStore, caplog: pytest.LogCaptureFixture, broken: bytes | None
) -> None:
    document = _document(api, "a")
    api.post("/backups", {})
    if broken is None:
        del store.objects[_key("a")]
        assert api.services.inspect()
        api.services.problems = api.services.inspect()
    else:
        store.objects[_key("a")] = broken
    with caplog.at_level(logging.WARNING):
        assert api.client.get("/internal/export").json()["problems"] == []
        files, part = api.export()
    assert part.excluded == ()  # type: ignore[union-attr]
    assert files["other/books/日付なし/a.pdf"] == _pdf("a")
    assert store.objects[_key("a")] == _pdf("a")
    # 次の検査を待たずに、画面の誤りも消える
    assert api.get("/health")["problems"] == []
    assert document in caplog.text


def test_older_backups_are_read_only_when_something_is_broken(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    _document(api, "a")
    for day in range(1, 5):
        api.post("/backups", {"name": f"2026010{day}-000000"})
    _document(api, "b")
    read: list[str] = []
    original = BackupDirectory.list

    def counted(self: BackupDirectory, names: str = "*") -> Any:
        read.append(names)
        return original(self, names)

    monkeypatch.setattr(BackupDirectory, "list", counted)
    api.post("/backups", {"name": "20260105-000000"})
    assert read == ["20260104-000000"]


@pytest.mark.parametrize("path", ["/backups", "/backups/monthly"])
def test_stopped_store_is_not_a_broken_document(api: Api, store: MemoryStore, path: str) -> None:
    _document(api, "a")
    store.is_down = True
    if path == "/backups":
        api.post(path, {}, 503)
    else:
        assert api.post(path)["state"] == "FAILED"
    assert api.get("/backups")["items"] == []


def test_same_file_repairs_the_document(
    api: Api, store: MemoryStore, caplog: pytest.LogCaptureFixture
) -> None:
    document = _document(api, "a")
    store.objects[_key("a")] = b"x"
    api.post("/backups", {})
    assert _repair(api, _pdf("other"), 422)["code"] == "document_not_matched"
    assert store.objects[_key("a")] == b"x"
    del store.objects[_key("a")]
    with caplog.at_level(logging.WARNING):
        [item] = _repair(api, _pdf("a"))["items"]
    assert document in caplog.text
    assert store.objects[_key("a")] == _pdf("a")
    # 直っても、バックアップを取り直すまでは知らせる
    assert item["is_repaired"]
    assert api.get("/documents")["total"] == 1
    api.post("/backups", {"name": "20990101-000000"})
    assert api.get(BROKEN)["items"] == []


def test_registering_the_same_file_again_repairs_it(api: Api, store: MemoryStore) -> None:
    _document(api, "a")
    store.objects[_key("a")] = b"x"
    _document(api, "a")
    assert store.objects[_key("a")] == _pdf("a")


def test_file_is_not_written_unless_it_is_known_to_be_broken(
    store: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.objects[_key("a")] = b"x"

    def unavailable(_: str) -> Any:
        raise ObjectStoreUnavailable

    with monkeypatch.context() as patched:
        patched.setattr(store, "read", unavailable)
        with pytest.raises(ObjectStoreUnavailable):
            store.put(_key("a"), io.BytesIO(_pdf("a")))
    assert store.objects[_key("a")] == b"x"
    with pytest.raises(ValueError, match="does not match"):
        store.put(_key("a"), io.BytesIO(_pdf("b")))
    assert store.objects[_key("a")] == b"x"


def _lost(api: Api, document_id: str, expect: int | None = None) -> Any:
    return api.post(f"{BROKEN}/{document_id}/lost", None, expect)


def test_lost_file_is_kept_in_the_records_but_not_told(api: Api, store: MemoryStore) -> None:
    shop = api.post("/partners", {"name": "架空商店"})["id"]
    fields = {"transaction_date": "2026-12-05", "amount": 11000, "partner_id": shop}
    broken = api.document(_pdf("a"), **fields)["id"]
    entry = api.entry("supplies", "cash", 11000, "2026-12-05", document_ids=[broken])
    assert _lost(api, broken, 409)["code"] == "document_file_exists"
    del store.objects[_key("a")]
    api.post("/backups", {"name": "20260101-000000"})
    assert api.services.inspect() == {"missing_document_file": 1}
    # 仕訳に結び付いたままで記録できる
    assert _lost(api, broken)["items"] == []
    _lost(api, broken)
    [shown] = api.get("/documents")["items"]
    assert shown["file_lost_at"]
    assert [x["entry"]["id"] for x in shown["links"]] == [entry["id"]]
    assert api.get("/health")["problems"] == []
    made = api.post("/backups", {"name": "20260102-000000"})
    assert made["excluded_count"] == 1
    assert _manifest(api, made["name"])["excluded"][0]["document_ids"] == [broken]
    assert api.get(BROKEN)["items"] == []
    # ZIP でも、確認を求めずに除く
    assert api.client.get("/internal/export").json()["problems"] == []
    _, part = api.export()
    assert [x.file.lost_at for x in part.excluded] == [shown["file_lost_at"]]  # type: ignore[union-attr]
    with api.services.database.read() as connection:
        rows = connection.execute(text("SELECT actor, found_at FROM document_file_loss")).all()
    assert rows == [("ui", None)]

    # 後から見つかれば戻せる
    _repair(api, _pdf("a"))
    assert api.get("/documents")["items"][0]["file_lost_at"] is None
    del store.objects[_key("a")]
    assert api.services.inspect() == {"missing_document_file": 1}


def test_lost_record_returns_with_the_backup(api: Api, store: MemoryStore) -> None:
    broken = _document(api, "a")
    del store.objects[_key("a")]
    _lost(api, broken)
    name = api.post("/backups", {})["name"]
    _repair(api, _pdf("a"))
    services = api.services
    assert run(["restore", name], lambda: services, MIGRATIONS) == 0
    assert api.get("/documents")["items"][0]["file_lost_at"]


def test_registering_the_same_file_ends_the_lost_record(api: Api, store: MemoryStore) -> None:
    broken = _document(api, "a")
    del store.objects[_key("a")]
    _lost(api, broken)
    _document(api, "a")
    assert {d["file_lost_at"] for d in api.get("/documents")["items"]} == {None}


def test_loss_is_not_recorded_while_the_store_is_stopped(api: Api, store: MemoryStore) -> None:
    broken = _document(api, "a")
    store.is_down = True
    assert _lost(api, broken, 503)["code"] == "object_store_unavailable"
    assert _lost(api, "none", 404)["code"] == "not_found"


def test_restore_tells_what_does_not_return(
    api: Api, store: MemoryStore, capsys: pytest.CaptureFixture[str]
) -> None:
    _document(api, "a")
    _document(api, "b")
    del store.objects[_key("a")]
    name = api.post("/backups", {})["name"]
    services = api.services
    assert run(["check", name], lambda: services, MIGRATIONS) == 0
    told = capsys.readouterr().err
    assert "次の 1 件は入っていないので、戻りません" in told
    assert "a.pdf（取ったときに、保管場所に無かった）" in told
    assert run(["restore", name], lambda: services, MIGRATIONS) == 0


def test_statement_can_be_repaired_or_recorded(
    api: Api, source: Any, april: bytes, store: MemoryStore
) -> None:
    api.upload(april)
    store.objects.clear()
    api.post("/backups", {})
    [item] = _repair(api, april)["items"]
    assert item["is_repaired"]
    store.objects.clear()
    assert _lost(api, item["document_id"])["items"] == []
