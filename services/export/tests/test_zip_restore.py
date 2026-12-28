"""ダウンロードした ZIP から、空の環境に戻す。"""

import hashlib
import io
import json
import shutil
import tarfile
import zipfile
from collections.abc import Callable, Collection, Iterator
from pathlib import Path
from typing import IO, Any

import pytest
from books.app import create_app as create_books
from books.services import MIGRATIONS, Services
from books.settings import Settings as BooksSettings
from conftest import SETTINGS, Api, MemoryStore
from export_contract import Check, Service
from exporter.archive import build
from fastapi.testclient import TestClient
from service_platform.restore import NOT_INCLUDED, run

PDF = b"%PDF-1.7 fictional"


class AppSource:
    """実物の決算サービスの材料。"""

    def __init__(self, api: Api) -> None:
        self.api = api

    def check(self) -> Check:
        raise NotImplementedError

    def open(self, allowed: Collection[str]) -> Iterator[tuple[Any, IO[bytes]]]:
        response = self.api.client.post("/internal/export", json={"allowed": list(allowed)})
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r|") as archive:
            for member in archive:
                content = archive.extractfile(member)
                assert content is not None
                yield member, content


def _settings(root: Path) -> BooksSettings:
    return BooksSettings(
        root / "data" / "books.sqlite", root / "backup", "http://127.0.0.1:1", "b", "", ""
    )


def _state(api: Api) -> Any:
    return [
        api.get(path)["items"] for path in ("/journal-entries", "/documents", "/documents?voided=1")
    ]


@pytest.fixture
def books(tmp_path: Path) -> Iterator[Api]:
    settings, store = _settings(tmp_path / "old"), MemoryStore()
    with TestClient(create_books(settings, store)) as client:
        api = Api(client, settings, store)
        api.post(
            "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
        )
        partner = api.post("/partners", {"name": "架空商店"})["id"]
        fields = {"transaction_date": "2026-12-05", "amount": 11000, "partner_id": partner}
        api.post("/backups/monthly")
        wrong = api.document(PDF, **fields)["id"]
        api.post(f"/documents/{wrong}/void", {"reason": "誤り"})
        right = api.document(PDF, **fields)["id"]
        api.document(PDF + b"2", kind="OTHER", file_name="メモ.pdf")
        api.entry("supplies", "cash", 11000, "2026-12-05", document_ids=[right])
        yield api


@pytest.fixture
def make(books: Api, tmp_path: Path) -> Callable[..., Path]:
    def apply(*allowed: str, service: Service = "books") -> Path:
        path = tmp_path / "架空の控え.zip"
        sources = {service: AppSource(books)}
        chunks = build(sources, {service: allowed}, "2026-12-27T15:30:00.000000Z", lambda _: None)
        path.write_bytes(b"".join(chunks))
        return path

    return apply


class New:
    """ボリュームも ./backup も無い、新しい環境。"""

    def __init__(self, root: Path) -> None:
        self.settings, self.store = _settings(root), MemoryStore()

    def run(self, *arguments: str) -> int:
        return run(list(arguments), lambda: Services.create(self.settings, self.store), MIGRATIONS)


@pytest.fixture
def new(tmp_path: Path) -> New:
    return New(tmp_path / "new")


def test_zip_returns_everything_to_an_empty_environment(
    books: Api, make: Callable[..., Path], new: New, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _state(books)
    path = str(make())
    assert new.run("zip-check", path) == 0
    assert not new.settings.backup_dir.exists()
    assert new.run("zip-load", path) == 0
    name = capsys.readouterr().out.strip()
    # 日本時間の、出力した日時
    assert name == "20261228-003000-from-zip"
    # 今のデータは、確認の後の restore まで変えない
    assert not new.settings.database_path.exists()
    assert new.run("check", name) == 0
    assert new.run("restore", name) == 0
    assert sorted(new.store.objects.values()) == [PDF, PDF + b"2"]
    with TestClient(create_books(new.settings, new.store)) as client:
        restored = Api(client, new.settings, new.store)
        assert _state(restored) == before
        assert restored.get("/health")["problems"] == []
        listed = {b["name"]: b["has_objects"] for b in restored.get("/backups")["items"]}
        [monthly] = [n for n in listed if n.endswith("-monthly")]
        assert listed == {name: True, monthly: False}
        # 戻した分は、今月の自動のバックアップと数えない
        assert restored.get("/backups/monthly")["state"] == "WAITING"
        assert restored.post("/backups/monthly")["state"] == "DONE"
        client.__exit__()
        # 毎月のデータベースにも戻せる
        assert new.run("restore", monthly) == 0
    with TestClient(create_books(new.settings, new.store)) as client:
        assert Api(client, new.settings, new.store).get("/journal-entries")["items"] == []


def test_loading_twice_uses_the_same_backup(
    make: Callable[..., Path], new: New, capsys: pytest.CaptureFixture[str]
) -> None:
    path = str(make())
    assert [new.run("zip-load", path) for _ in range(2)] == [0, 0]
    name = capsys.readouterr().out.split()[0]
    database = new.settings.backup_dir / name / "books" / "database.sqlite"
    database.write_bytes(b"x")
    assert new.run("zip-load", path) == 1
    assert f"backup/{name}/books" in capsys.readouterr().err


def test_excluded_documents_are_told(
    books: Api,
    make: Callable[..., Path],
    new: New,
    store_key: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    memo = next(d for d in books.get("/documents")["items"] if d["kind"] == "OTHER")
    del books.store.objects[store_key]  # type: ignore[attr-defined]
    path = str(make(memo["id"]))
    assert new.run("zip-check", path) == 0
    told = capsys.readouterr().err
    assert "次の 1 件は入っていないので、戻りません" in told
    assert "メモ.pdf（出力したときに、保管場所に無かった）" in told
    # 展開したバックアップに引き継ぎ、続けるかを確かめる前の検査で示す
    assert new.run("zip-load", path) == 0
    name = capsys.readouterr().out.strip()
    assert new.run("check", name) == 0
    assert "メモ.pdf（取ったときに、保管場所に無かった）" in capsys.readouterr().err
    assert new.run("restore", name) == 0
    with TestClient(create_books(new.settings, new.store)) as client:
        restored = Api(client, new.settings, new.store)
        [item] = restored.get("/backups/broken-documents")["items"]
        assert item["file_name"] == "メモ.pdf"
        # 戻した後も、バックアップを取れる
        assert restored.post("/backups", {})["excluded_count"] == 1


@pytest.fixture
def store_key() -> str:
    sha256 = hashlib.sha256(PDF + b"2").hexdigest()
    return f"documents/{sha256[:2]}/{sha256}"


def _rewrite(path: Path, change: Callable[[dict[str, bytes]], None]) -> None:
    with zipfile.ZipFile(path) as archive:
        contents = {n: archive.read(n) for n in archive.namelist()}
    change(contents)
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in contents.items():
            archive.writestr(name, content)


def _edit(change: Callable[[Any], None]) -> Callable[[dict[str, bytes]], None]:
    def apply(contents: dict[str, bytes]) -> None:
        manifest = json.loads(contents["manifest.json"])
        change(manifest)
        contents["manifest.json"] = json.dumps(manifest).encode()

    return apply


def _set_key(value: str) -> Callable[[Any], None]:
    def apply(manifest: Any) -> None:
        for file in manifest["parts"][0]["files"]:
            if file["role"] == "DOCUMENT":
                file["object_key"] = value

    return apply


def _set_date(manifest: Any) -> None:
    manifest["created_at"] = "x"


def _set_revision(manifest: Any) -> None:
    manifest["parts"][0]["files"][0]["schema_revision"] = "9999"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda c: c.pop("manifest.json"), "壊れているか"),
        (lambda c: c.pop("db-snapshot/latest/books.sqlite"), "壊れているか"),
        (lambda c: c.update({"other/books/日付なし/メモ.pdf": b"x"}), "壊れているか"),
        (_edit(_set_key("../../../data/books.sqlite")), "壊れているか"),
        (_edit(_set_key("documents/00/" + "0" * 64)), "壊れているか"),
        (_edit(_set_date), "壊れているか"),
        (lambda c: c.update({"manifest.json": b"\xff\xfe"}), "壊れているか"),
        (_edit(_set_revision), "新しい版"),
        (_edit(lambda m: m.update(format=4, added=1)), "新しい版"),
    ],
)
def test_changed_zip_is_rejected(
    make: Callable[..., Path],
    new: New,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, bytes]], None],
    reason: str,
) -> None:
    path = make()
    _rewrite(path, change)
    assert new.run("zip-load", str(path)) == 1
    assert reason in capsys.readouterr().err
    assert not new.settings.backup_dir.exists() or not list(new.settings.backup_dir.iterdir())
    assert not new.settings.database_path.exists()


@pytest.mark.parametrize("kept", [0.0, 0.5, 0.999])
def test_cut_zip_is_rejected(make: Callable[..., Path], new: New, kept: float) -> None:
    path = make()
    content = path.read_bytes()
    path.write_bytes(content[: int(len(content) * kept)])
    assert [new.run(c, str(path)) for c in ("zip-check", "zip-load")] == [1, 1]


def test_content_larger_than_recorded_is_not_written(
    make: Callable[..., Path], new: New, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make()
    name = "other/books/日付なし/メモ.pdf"
    _rewrite(path, lambda c: c.update({name: b"\0" * 5_000_000}))
    opened: list[object] = []
    original = zipfile.ZipFile.open

    def watch(self: zipfile.ZipFile, file: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(file)
        return original(self, file, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", watch)
    assert new.run("zip-load", str(path)) == 1
    assert name not in opened


def test_list_that_is_too_large_is_not_read(
    make: Callable[..., Path], new: New, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("service_platform.zip_import.MAX_LIST_BYTES", 100)
    assert new.run("zip-check", str(make())) == 1


def test_every_damaged_byte_of_the_list_is_told(
    make: Callable[..., Path], new: New, capsys: pytest.CaptureFixture[str]
) -> None:
    """どの壊れ方でも、案内を出して断るか、正しく読める。例外では終わらない。"""
    path = make()
    content = path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        start = archive.getinfo("manifest.json").header_offset
    for at in range(start, len(content), 7):
        damaged = bytearray(content)
        damaged[at] ^= 0xFF
        path.write_bytes(damaged)
        if new.run("zip-check", str(path)) != 0:
            assert "今のデータは変えていません" in capsys.readouterr().err


def test_unreadable_disk_is_told_apart(
    make: Callable[..., Path],
    new: New,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = str(make())

    def fail(*_: object) -> bytes:
        raise OSError(5, "I/O error")

    monkeypatch.setattr(zipfile.ZipExtFile, "read", fail)
    for command in ("zip-check", "zip-load"):
        assert new.run(command, path) == 1
        assert "ZIP を読めません" in capsys.readouterr().err


def test_every_damaged_byte_of_a_file_is_found(make: Callable[..., Path], new: New) -> None:
    path = make()
    content = bytearray(path.read_bytes())
    for at in range(100, len(content), len(content) // 40):
        damaged = bytearray(content)
        damaged[at] ^= 0xFF
        path.write_bytes(damaged)
        status = new.run("zip-load", str(path))
        # 目次の日時のように、内容に影響しない所だけは、通ってよい
        if status == 0:
            loaded = next(new.settings.backup_dir.glob("*-from-zip"))
            manifest = json.loads((loaded / "books" / "manifest.json").read_text())
            for file, sha256 in manifest["files"].items():
                found = (loaded / "books" / file).read_bytes()
                assert hashlib.sha256(found).hexdigest() == sha256
            shutil.rmtree(new.settings.backup_dir)


def test_zip_without_the_service_is_told_apart(make: Callable[..., Path], new: New) -> None:
    path = make()

    def other(manifest: Any) -> None:
        manifest["parts"][0]["service"] = "filing"

    _rewrite(path, _edit(other))
    assert [new.run(c, str(path)) for c in ("zip-check", "zip-load")] == [NOT_INCLUDED] * 2


def test_full_disk_is_told(
    make: Callable[..., Path],
    new: New,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    usage = shutil._ntuple_diskusage(10, 10, 0)  # type: ignore[attr-defined]
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)
    assert new.run("zip-load", str(make())) == 1
    assert "空き容量" in capsys.readouterr().err
