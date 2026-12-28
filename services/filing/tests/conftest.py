import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app as create_books_app
from books.services import Services as BooksServices
from books.settings import Settings as BooksSettings
from conftest import SETTINGS, MemoryStore, reuse_first_start
from conftest import Api as BooksApi
from fastapi.testclient import TestClient
from filing.app import create_app
from filing.books_client import PREFIX, BooksClient, BooksUnavailable, Reply
from filing.services import Services
from filing.settings import Settings
from filing.usecase.context import Context


@pytest.fixture(scope="session", autouse=True)
def first_start(tmp_path_factory: pytest.TempPathFactory) -> None:
    root = tmp_path_factory.mktemp("first-start")
    for services in (BooksServices, Services):
        reuse_first_start(services, root)


class FakeTransport:
    """決算サービスの実物のアプリケーションに、テストの中で接続する。"""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.is_down = False

    def get(self, path: str) -> Reply:
        if self.is_down:
            raise BooksUnavailable
        response = self.client.get(PREFIX + path, headers={"X-Actor": "client:filing"})
        return Reply(response.status_code, response.content)


class Api(BooksApi):
    prefix = "/api/filing/v1"
    transport: FakeTransport

    def import_closing(self, kind: str = "FINAL", year: int = 2026, **extra: Any) -> Any:
        """決算サービスの今の決算を取り込む。"""
        body = {"kind": kind}
        if kind == "FINAL":
            status = self.get(f"/filing-years/{year}/closing-status")
            body["snapshot_id"] = status["available"]["snapshot_id"]
        return self.post(f"/filing-years/{year}/closing-imports", body, **extra)

    def services_context(self, connection: Any) -> Context:
        return Context(connection, "ui")

    def status(self, year: int = 2026) -> str:
        return str(self.get(f"/filing-years/{year}/closing-status")["status"])


@contextmanager
def open_books(tmp_path: Path, store: MemoryStore) -> Iterator[BooksApi]:
    settings = BooksSettings(
        database_path=tmp_path / "books" / "books.sqlite",
        backup_dir=tmp_path / "backup",
        s3_endpoint="http://127.0.0.1:1",
        s3_bucket="books",
        s3_access_key="",
        s3_secret_key="",
    )
    with TestClient(create_books_app(settings, store)) as client:
        yield BooksApi(client, settings, store)


@contextmanager
def open_filing(settings: Settings, store: MemoryStore, books: BooksApi) -> Iterator[Api]:
    transport = FakeTransport(books.client)
    with TestClient(create_app(settings, store, BooksClient(transport))) as client:
        api = Api(client, settings, store)  # type: ignore[arg-type]
        api.transport = transport
        yield api


@pytest.fixture
def books(tmp_path: Path) -> Iterator[BooksApi]:
    """売上 1 件と経費 1 件のある、2026 年分の帳簿。"""
    with open_books(tmp_path, MemoryStore()) as api:
        api.post(
            "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
        )
        api.entry("ordinary_deposit", "sales", 3_000_000, "2026-04-10")
        api.entry("supplies", "ordinary_deposit", 100_000, "2026-05-10")
        yield api


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "filing" / "filing.sqlite",
        backup_dir=tmp_path / "backup",
        books_url="http://127.0.0.1:1",
        s3_endpoint="http://127.0.0.1:1",
        s3_bucket="filing",
        s3_access_key="",
        s3_secret_key="",
    )


@pytest.fixture
def empty(settings: Settings, books: BooksApi) -> Iterator[Api]:
    with open_filing(settings, MemoryStore(), books) as api:
        yield api


@pytest.fixture
def updated(tmp_path: Path, settings: Settings) -> Iterator[tuple[BooksApi, Api]]:
    """契約の版 1.1 で決算を締め、申告を確定したデータベースを、今の版で開いたもの。"""
    stores = []
    for name in ("books", "filing"):
        path = tmp_path / name / f"{name}.sqlite"
        path.parent.mkdir()
        dump = Path(__file__).parent / "fixtures" / "contract-1.1" / f"{name}.sql"
        with closing(sqlite3.connect(path)) as c:
            c.executescript(dump.read_text(encoding="utf8"))
            store = MemoryStore()
            store.objects = {k: b"" for (k,) in c.execute("SELECT object_key FROM document")}
        stores.append(store)
    with (
        open_books(tmp_path, stores[0]) as books,
        open_filing(settings, stores[1], books) as api,
    ):
        yield books, api


@pytest.fixture
def api(empty: Api) -> Api:
    """2026 年分を作った状態。"""
    empty.post("/filing-years", {"year": 2026})
    return empty


TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空 太郎",
    "name_kana": "カクウ タロウ",
    "postal_code": "100-0000",
    "address": "東京都千代田区架空町1-2-3",
    "birth_date": "1990-01-01",
    "tax_office": "麹町",
}
INPUTS = "/filing-years/2026/filing-inputs"


@pytest.fixture
def filled(api: Api, books: BooksApi) -> Api:
    """締めた決算を取り込み、申告する人を登録し、確認に答えた状態。"""
    books.answer_all()
    books.close()
    api.import_closing()
    api.post(INPUTS, TAXPAYER)
    for code in ("UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"):
        api.post("/filing-years/2026/confirmations", {"code": code, "answer": "NONE"})
    return api
