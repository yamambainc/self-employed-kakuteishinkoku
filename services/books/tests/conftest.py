import csv
import io
import itertools
import os
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import IO, Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from books.app import create_app
from books.services import Services as BooksServices
from books.settings import Settings
from export_contract import FAILURE, PART, Failure, Part
from fastapi.testclient import TestClient
from service_platform.objectstore import ObjectStore, ObjectStoreUnavailable
from sqlalchemy import MetaData, create_engine, text

SYNTHETIC = Path(__file__).parents[3] / "testdata" / "synthetic"


def examples(full: int) -> int:
    """作った入力で確かめる数。ふだんは減らし、scripts/check-full.sh では全部を試す。"""
    return full if os.environ.get("TESTS") == "full" else max(5, full // 6)


def reuse_first_start(services: type[Any], root: Path) -> None:
    """空の環境での最初の起動の結果を、次から写して使う。

    マイグレーションと初期の値の登録は、テストのプロセスごとに 1 回だけ、本物を動かす。
    写した後も本物の起動の処理を通すので、違いは、すでに済んでいることだけになる。
    """
    original = services.start
    template = root / f"{services.__module__}.sqlite"

    def start(self: Any) -> None:
        path = self.database.path
        is_first = not path.exists()
        if is_first and template.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(template, path)
        original(self)
        if is_first and not template.exists():
            with closing(sqlite3.connect(path)) as made, closing(sqlite3.connect(template)) as copy:
                made.backup(copy)

    services.start = start


@pytest.fixture(scope="session", autouse=True)
def first_start(tmp_path_factory: pytest.TempPathFactory) -> None:
    reuse_first_start(BooksServices, tmp_path_factory.mktemp("first-start"))


class MemoryStore(ObjectStore):
    """保管場所の代わり。is_down にすると、止まっているときの動きになる。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.is_down = False

    def _check(self) -> None:
        if self.is_down:
            raise ObjectStoreUnavailable

    def put(self, key: str, body: IO[bytes]) -> None:
        self._check()
        body.seek(0)
        self.objects.setdefault(key, body.read())

    def exists(self, key: str) -> bool:
        self._check()
        return key in self.objects

    def read(self, key: str) -> Iterator[bytes]:
        self._check()
        if key not in self.objects:
            raise FileNotFoundError(key)
        return iter([self.objects[key]])

    def keys(self) -> set[str]:
        self._check()
        return set(self.objects)


class Api:
    """応答の状態コードを確かめて、JSON を返すクライアント。"""

    prefix = "/api/books/v1"

    def __init__(self, client: TestClient, settings: Settings, store: ObjectStore) -> None:
        self.client = client
        self.settings = settings
        self.store = store
        self._keys = itertools.count()

    @property
    def services(self) -> Any:
        return self.client.app.state.services  # type: ignore[attr-defined]

    def call(self, method: str, path: str, expect: int | None = None, **kwargs: Any) -> Any:
        headers = {"X-Actor": "ui", **kwargs.pop("headers", {})}
        if method == "POST":
            headers.setdefault("Idempotency-Key", f"test-key-{next(self._keys)}")
        response = self.client.request(method, self.prefix + path, headers=headers, **kwargs)
        wanted = (expect,) if expect else (200, 201)
        assert response.status_code in wanted, (response.status_code, response.text)
        return response.json()

    def get(self, path: str, expect: int | None = None, **params: Any) -> Any:
        return self.call("GET", path, expect, params=params)

    def post(self, path: str, json: Any = None, expect: int | None = None, **kwargs: Any) -> Any:
        return self.call("POST", path, expect, json=json, **kwargs)

    def put(self, path: str, json: Any, expect: int | None = None) -> Any:
        return self.call("PUT", path, expect, json=json)

    def patch(self, path: str, json: Any, expect: int | None = None) -> Any:
        return self.call("PATCH", path, expect, json=json)

    def delete(self, path: str, expect: int | None = None) -> Any:
        return self.call("DELETE", path, expect)

    def upload(
        self, content: bytes, expect: int | None = None, *, dry_run: bool = False, **data: Any
    ) -> Any:
        return self.call(
            "POST",
            "/imports",
            expect,
            params={"dry_run": dry_run},
            files={"file": ("statement.csv", content, "text/csv")},
            data=data,
        )

    def document(self, content: bytes, expect: int | None = None, **data: Any) -> Any:
        name = data.pop("file_name", "receipt.pdf")
        fields = {"kind": "RECEIPT", "received_as": "ELECTRONIC", **data}
        return self.call("POST", "/documents", expect, files={"file": (name, content)}, data=fields)

    def entry(self, debit: str, credit: str, amount: int, day: str, **extra: Any) -> Any:
        return self.post(
            "/journal-entries",
            {
                "entry_date": day,
                "lines": [
                    {"side": "DEBIT", "account_code": debit, "amount": amount},
                    {"side": "CREDIT", "account_code": credit, "amount": amount},
                ],
                **extra,
            },
        )

    def answer_all(self, year: int = 2026) -> None:
        """締めるために要る確認に答える。"""
        path = f"/fiscal-years/{year}/confirmations"
        for item in self.get(path)["items"]:
            answer = {"OTHER_TAXABLE_SALES": "NONE", "PRIOR_TAXABLE_PERIOD": "NO"}
            self.post(path, {"code": item["code"], "answer": answer.get(item["code"], "YES")})
        self.keep_receipts_on_paper(year)

    def undocumented(self, year: int = 2026) -> list[str]:
        """証憑の扱いが決まっていない経費の仕訳。"""
        period = {"from": f"{year}-01-01", "to": f"{year}-12-31"}
        found = self.get("/journal-entries", document_status="UNDECIDED", limit=200, **period)
        assert found["next_cursor"] is None
        return [x["id"] for x in found["items"]]

    def keep_receipts_on_paper(self, year: int = 2026) -> None:
        if entry_ids := self.undocumented(year):
            body = {"entry_ids": entry_ids, "handling": "PAPER"}
            self.post("/journal-entries/document-handling", body)

    def adjust(self, kind: str, year: int = 2026) -> Any:
        """計算した決算の仕訳を登録する。"""
        path = f"/fiscal-years/{year}/adjustments/{kind}"
        return self.post(path, {"expected_input_hash": self.get(path)["input_hash"]})

    def export(self, *allowed: str) -> tuple[dict[str, bytes], Part | Failure]:
        """ZIP の材料の、パスごとの内容と、最後に付く一覧か失敗の理由。"""
        response = self.client.post("/internal/export", json={"allowed": allowed})
        assert response.status_code == 200, response.text
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r|") as tar:
            members = [(m.name, tar.extractfile(m).read()) for m in tar]  # type: ignore[union-attr]
        *files, (last, body) = members
        assert last in (PART, FAILURE)
        assert len({name for name, _ in files}) == len(files)
        return dict(files), (Part if last == PART else Failure).model_validate_json(body)

    def close(self, year: int = 2026, expect: int | None = None) -> Any:
        """締められるはずのときは、残っている経費の証憑を、紙で保管していることにする。"""
        if expect is None:
            self.keep_receipts_on_paper(year)
        return self.post(f"/fiscal-years/{year}/close", {}, expect)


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


def assert_schema_is_defined(connection: Any, metadata: MetaData, statements: list[str]) -> None:
    """マイグレーションで作ったものが、テーブルとトリガーの定義と同じであることを確かめる。"""
    assert compare_metadata(MigrationContext.configure(connection), metadata) == []
    migrated = _definitions(connection)
    fresh = create_engine("sqlite://")
    with fresh.begin() as c:
        metadata.create_all(c)
        for sql in statements:
            c.execute(text(sql))
        defined = _definitions(c)
    assert migrated == defined


SETTINGS = {"return_type": "BLUE", "consumption_tax_method": "EXEMPT"}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "data" / "books.sqlite",
        backup_dir=tmp_path / "backup",
        s3_endpoint="http://127.0.0.1:1",
        s3_bucket="books",
        s3_access_key="",
        s3_secret_key="",
    )


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


@pytest.fixture
def empty(settings: Settings, store: MemoryStore) -> Iterator[Api]:
    with TestClient(create_app(settings, store), raise_server_exceptions=True) as client:
        yield Api(client, settings, store)


@pytest.fixture
def api(empty: Api) -> Api:
    """2026 年分を作った状態。"""
    empty.post(
        "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
    )
    return empty


@pytest.fixture
def april() -> bytes:
    return (SYNTHETIC / "gmo_aozora_2026-04.csv").read_bytes()


@pytest.fixture
def may() -> bytes:
    return (SYNTHETIC / "gmo_aozora_2026-05.csv").read_bytes()


@pytest.fixture
def april_may() -> bytes:
    return (SYNTHETIC / "gmo_aozora_2026-04_05.csv").read_bytes()


@pytest.fixture
def source(api: Api, april: bytes) -> Any:
    """架空の口座を、取込元に登録する。"""
    detected = api.upload(april, 422, dry_run=True)["detected"]
    return api.post(
        "/import-sources",
        {
            "name": "事業用口座",
            "nature": "LEDGER",
            "ledger_account_code": "ordinary_deposit",
            "external_account_hash": detected["external_account_hash"],
            "account_label": detected["account_label"],
        },
    )


@pytest.fixture
def edit() -> Callable[[bytes, Callable[[list[list[str]]], None]], bytes]:
    """CSV の行を書き換えた、壊れたファイルを作る。"""

    def apply(content: bytes, change: Callable[[list[list[str]]], None]) -> bytes:
        rows = list(csv.reader(io.StringIO(content.decode("cp932"), newline="")))
        change(rows)
        out = io.StringIO()
        csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(rows)
        return out.getvalue().encode("cp932")

    return apply


@pytest.fixture(scope="session")
def gateway_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """versitygw が、ファイルを置く場所。"""
    return tmp_path_factory.mktemp("objects")


@pytest.fixture(scope="session")
def gateway(gateway_root: Path) -> Iterator[str]:
    """versitygw の実物を起動し、URL を返す。"""
    binary = os.environ.get("VERSITYGW")
    if not binary:
        pytest.skip("VERSITYGW が設定されていない")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [binary, "--port", f"127.0.0.1:{port}", "--quiet", "posix", "--fsync", str(gateway_root)],
        env={"ROOT_ACCESS_KEY": "test-access", "ROOT_SECRET_KEY": "test-secret"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait()
