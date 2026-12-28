"""届いた材料から、1 つの ZIP を作る。"""

import csv
import hashlib
import http.server
import io
import tarfile
import threading
import time
import unicodedata
import zipfile
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import IO, Any

import pytest
import uvicorn
from books.app import create_app as create_books
from books.settings import Settings as BooksSettings
from conftest import SETTINGS, Api, MemoryStore
from export_contract import (
    FAILURE,
    PART,
    Check,
    Excluded,
    Failure,
    File,
    Manifest,
    Part,
    Paths,
    Service,
)
from exporter.app import create_app
from exporter.settings import Settings
from exporter.sources import HttpSource, SourceUnavailable
from fastapi.testclient import TestClient

AT = "2026-12-04T15:30:00.000000Z"
EXPORTS = "/api/export/v1/exports"


def _file(path: str, content: bytes, **extra: Any) -> File:
    return File(
        key=path,
        role="DOCUMENT",
        path=path,
        sha256=hashlib.sha256(content).hexdigest(),
        byte_size=len(content),
        created_at=AT,
        label="領収書",
        **extra,
    )


class FakeSource:
    """決めた内容を渡す。cut_after 個のファイルで、接続を切る。"""

    def __init__(self, service: Service, contents: dict[str, bytes], **extra: Any) -> None:
        self.service: Service = service
        self.contents = contents
        self.files = [_file(p, c, **extra) for p, c in contents.items()]
        self.missing: list[Excluded] = []
        self.damaged: list[Excluded] = []
        self.cut_after: int | None = None
        self.is_down = False

    def check(self) -> Check:
        if self.is_down:
            raise SourceUnavailable
        return Check(
            service=self.service,
            file_count=len(self.files),
            byte_size=sum(f.byte_size for f in self.files),
            problems=tuple(self.missing),
        )

    def open(self, allowed: Collection[str]) -> Iterator[tuple[tarfile.TarInfo, IO[bytes]]]:
        broken = [*self.missing, *self.damaged]
        for i, (path, content) in enumerate(self.contents.items()):
            if i == self.cut_after:
                raise ConnectionResetError
            yield self._member(path, content)
        left = tuple(p for p in broken if p.file.key not in allowed)
        if left:
            yield self._member(FAILURE, Failure(title="壊れています", problems=left))
            return
        part = Part(
            service=self.service,
            created_at=AT,
            files=tuple(self.files),
            excluded=tuple(broken),
            notes=("2026 年分は、決算を締めていないので、帳簿が入っていません。",),
        )
        yield self._member(PART, part)

    def _member(self, name: str, body: Any) -> tuple[tarfile.TarInfo, IO[bytes]]:
        content = body if isinstance(body, bytes) else body.model_dump_json().encode()
        info = tarfile.TarInfo(name)
        info.size = len(content)
        info.mtime = 1_796_398_200
        return info, io.BytesIO(content)


@pytest.fixture
def books() -> FakeSource:
    contents = {
        "receipt/2026-12/架空商店/2026-12-05_11000.pdf": b"%PDF-1.7 fictional" * 100_000,
        "statements/口座/2026-04-01_2026-04-30.csv": b"1,2\r\n" * 1000,
    }
    return FakeSource(
        "books", contents, amount=11000, counterparty="=架空商店", transaction_date="2026-12-05"
    )


@pytest.fixture
def filing() -> FakeSource:
    return FakeSource("filing", {"certificates/2026/控除証明書.pdf": b"%PDF-1.7 x"})


@pytest.fixture
def client(books: FakeSource, filing: FakeSource) -> Iterator[TestClient]:
    app = create_app(Settings("", ""), {"books": books, "filing": filing})
    with TestClient(app, raise_server_exceptions=False) as found:
        yield found


def _create(client: TestClient, **body: Any) -> Any:
    response = client.post(EXPORTS, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _download(client: TestClient, made: Any) -> bytes:
    """実際に届いた分。途中で切れることがある。"""
    received = bytearray()
    try:
        with client.stream("GET", f"{EXPORTS}/{made['id']}/download") as response:
            assert response.status_code == 200
            for chunk in response.iter_raw():
                received += chunk
    except Exception:
        return bytes(received)
    return bytes(received)


def _state(client: TestClient, made: Any) -> Any:
    return client.get(f"{EXPORTS}/{made['id']}").json()


def _csv(archive: zipfile.ZipFile) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(archive.read("index.csv").decode("utf-8-sig"))))


def test_both_parts_are_in_one_zip(
    client: TestClient, books: FakeSource, filing: FakeSource
) -> None:
    made = _create(client)
    assert (made["state"], made["services"]) == ("READY", ["books", "filing"])
    archive = zipfile.ZipFile(io.BytesIO(_download(client, made)))
    assert archive.testzip() is None
    contents = books.contents | filing.contents
    assert {n: archive.read(n) for n in contents} == contents
    # 復元では、最後にあることを、書き終えた印にする
    assert archive.namelist()[-3:] == ["README.txt", "index.csv", "manifest.json"]
    for info in archive.infolist():
        # 日本語の名前を、Windows と macOS が UTF-8 と見分ける印
        assert info.filename.isascii() or info.flag_bits & 0x800
    receipt = archive.getinfo(next(iter(books.contents)))
    assert receipt.date_time == (2026, 12, 5, 0, 30, 0)
    manifest = Manifest.model_validate_json(archive.read("manifest.json"))
    assert [p.service for p in manifest.parts] == ["books", "filing"]
    for name, sha256 in manifest.texts.items():
        assert hashlib.sha256(archive.read(name)).hexdigest() == sha256
    rows = _csv(archive)
    assert {r["パス"] for r in rows} == set(contents)
    # 表計算で、数式として読ませない
    assert {r["取引先"] for r in rows} == {"'=架空商店", ""}
    readme = archive.read("README.txt").decode("utf-8-sig")
    assert "決算を締めていない" in readme
    assert "\n" not in readme.replace("\r\n", "")
    done = _state(client, made)
    assert (done["state"], done["reason"]) == ("DONE", None)
    assert done["notes"]
    # 同じ出力を、もう一度は使えない
    again = client.get(f"{EXPORTS}/{made['id']}/download")
    assert (again.status_code, again.json()["code"]) == (409, "export_used")


def test_one_service_can_be_exported_after_confirmation(
    client: TestClient, filing: FakeSource
) -> None:
    filing.is_down = True
    asked = _create(client)
    assert (asked["state"], asked["unavailable"]) == ("NEEDS_CONFIRMATION", ["filing"])
    assert client.get(f"{EXPORTS}/{asked['id']}/download").status_code == 409
    made = _create(client, services=["books"])
    assert made["file_name"].endswith("-books-only.zip")
    archive = zipfile.ZipFile(io.BytesIO(_download(client, made)))
    assert "申告の分の全部" in archive.read("README.txt").decode("utf-8-sig")


@pytest.mark.parametrize("cut_after", [0, 1])
def test_cut_export_cannot_be_opened(
    client: TestClient, books: FakeSource, filing: FakeSource, cut_after: int
) -> None:
    books.cut_after = cut_after
    made = _create(client)
    received = _download(client, made)
    if received:
        with pytest.raises(zipfile.BadZipFile):
            zipfile.ZipFile(io.BytesIO(received))
    failed = _state(client, made)
    assert failed["state"] == "FAILED"
    assert "接続が切れました" in failed["reason"]


def test_broken_files_are_told_and_can_be_left_out(client: TestClient, books: FakeSource) -> None:
    missing = _file("receipt/a.pdf", b"a", file_name="a.pdf")
    damaged = _file("receipt/b.pdf", b"b", file_name="b.pdf")
    books.missing = [Excluded(file=missing, reason="MISSING")]
    books.damaged = [Excluded(file=damaged, reason="DAMAGED")]
    asked = _create(client)
    assert asked["state"] == "NEEDS_CONFIRMATION"
    assert [(p["file_name"], p["reason"]) for p in asked["problems"]] == [("a.pdf", "MISSING")]
    allowed = [{"service": "books", "key": missing.key}]
    # 壊れていることは、読むまで分からない
    made = _create(client, allowed=allowed)
    assert made["state"] == "READY"
    _download(client, made)
    failed = _state(client, made)
    assert (failed["state"], failed["reason"]) == ("FAILED", "壊れています")
    assert [p["key"] for p in failed["problems"]] == [damaged.key]
    made = _create(client, allowed=[*allowed, {"service": "books", "key": damaged.key}])
    archive = zipfile.ZipFile(io.BytesIO(_download(client, made)))
    reasons = {r["元のファイル名"]: r["入っていない理由"] for r in _csv(archive)}
    assert reasons["a.pdf"].startswith("保管場所に無かった")
    assert reasons["b.pdf"].startswith("壊れていた")
    assert "ファイル 2 件" in archive.read("README.txt").decode("utf-8-sig")
    manifest = Manifest.model_validate_json(archive.read("manifest.json"))
    assert len(manifest.parts[0].excluded) == 2


@pytest.mark.parametrize(
    "path", ["../x/a.pdf", "a.pdf", "/a/b.pdf", "CERTIFICATES/2026/控除証明書.PDF"]
)
def test_unsafe_or_repeated_path_is_rejected(
    client: TestClient, books: FakeSource, filing: FakeSource, path: str
) -> None:
    books.contents = {path: b"x"}
    made = _create(client)
    _download(client, made)
    assert _state(client, made)["state"] == "FAILED"


def test_content_that_differs_from_the_list_is_rejected(
    client: TestClient, books: FakeSource
) -> None:
    books.contents = {path: c + b"x" for path, c in books.contents.items()}
    made = _create(client)
    _download(client, made)
    assert _state(client, made)["state"] == "FAILED"


@pytest.mark.parametrize("end", [512 + 5000, 512 + 10240])
def test_truncated_tar_is_rejected(end: int) -> None:
    """HTTP としては正しく終わっていても、最後の一覧が無ければ失敗にする。"""
    content = b"%PDF-1.7 x" * 1000
    info = tarfile.TarInfo("receipt/a.pdf")
    info.size = len(content)
    whole = io.BytesIO()
    with tarfile.open(fileobj=whole, mode="w") as archive:
        archive.addfile(info, io.BytesIO(content))
    # 1 つ目のファイルの途中か、その直後まで
    body = whole.getvalue()[:end]

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            check = Check(service="books", file_count=1, byte_size=1, problems=())
            self._reply(check.model_dump_json().encode())

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self._reply(body)

        def _reply(self, content: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        source = HttpSource(f"http://127.0.0.1:{server.server_port}")
        app = create_app(Settings("", ""), {"books": source})
        with TestClient(app, raise_server_exceptions=False) as client:
            made = _create(client, services=["books"])
            received = _download(client, made)
            assert _state(client, made)["state"] == "FAILED"
        server.shutdown()
    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO(received))


def test_unknown_export_is_not_found(client: TestClient) -> None:
    assert client.get(f"{EXPORTS}/none").status_code == 404
    assert client.get(f"{EXPORTS}/none/download").status_code == 404


def test_real_books_are_received_over_http(tmp_path: Path) -> None:
    settings = BooksSettings(
        tmp_path / "data" / "books.sqlite", tmp_path / "backup", "http://127.0.0.1:1", "b", "", ""
    )
    store = MemoryStore()
    app = create_books(settings, store)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        source = HttpSource(f"http://127.0.0.1:{port}")
        api = Api(TestClient(app), settings, store)
        api.post(
            "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
        )
        key = api.document(b"%PDF-1.7 x", kind="OTHER", file_name="メモ.pdf")["id"]
        down = HttpSource("http://127.0.0.1:1")
        with TestClient(create_app(Settings("", ""), {"books": source, "filing": down})) as client:
            assert _create(client)["unavailable"] == ["filing"]
            made = _create(client, services=["books"])
            archive = zipfile.ZipFile(io.BytesIO(_download(client, made)))
            assert set(archive.namelist()) == {
                "db-snapshot/latest/books.sqlite",
                "other/books/日付なし/メモ.pdf",
                "README.txt",
                "index.csv",
                "manifest.json",
            }
            # サービスが返したエラーを、そのまま示す
            store.is_down = True
            response = client.post(EXPORTS, json={"services": ["books"]})
            assert response.json()["code"] == "object_store_unavailable"
            store.is_down = False
            store.objects.clear()
            [problem] = _create(client, services=["books"])["problems"]
            assert (problem["key"], problem["reason"]) == (key, "MISSING")
    finally:
        server.should_exit = True
        thread.join()


NAMES = [
    "架空商店",
    "ガス（濁点を分けた名前）",
    'A/B\\C:D*E?F"G<H>I|J',
    "CON",
    "末尾の点と空白. ",
    "髙橋﨑①㈱",
    "𠮷野家😀",
    "ABC",
    "abc",
    "長い名前" * 30,
]


@pytest.mark.parametrize("limit", [None, 1000])
def test_names_can_be_extracted_on_windows_and_macos(
    client: TestClient, books: FakeSource, monkeypatch: pytest.MonkeyPatch, limit: int | None
) -> None:
    """limit は、4 GB を超えるときの形式を、小さい ZIP で使わせるためのもの。"""
    if limit:
        monkeypatch.setattr(zipfile, "ZIP64_LIMIT", limit)
    paths = Paths()
    names = [paths.file(paths.directory(n, n), n, ".pdf") for n in NAMES for _ in range(2)]
    books.contents = {f"receipt/2026-12/{n}": n.encode() * 100 for n in names}
    books.files = [_file(p, c) for p, c in books.contents.items()]
    archive = zipfile.ZipFile(io.BytesIO(_download(client, _create(client))))
    assert archive.testzip() is None
    assert {n: archive.read(n) for n in books.contents} == books.contents
    infos = archive.infolist()
    assert len({i.filename.casefold() for i in infos}) == len(infos)
    for info in infos:
        assert info.filename.isascii() or info.flag_bits & 0x800
        assert unicodedata.is_normalized("NFC", info.filename)
        for part in info.filename.split("/"):
            assert len(part.encode()) <= 255
            assert not set(part) & set('\\:*?"<>|')
            assert part == part.strip(" ").rstrip(".")
            assert part.split(".")[0].upper() not in ("CON", "PRN", "AUX", "NUL")
