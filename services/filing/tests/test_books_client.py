"""決算サービスへの接続の誤り。"""

import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from filing import books_client
from filing.books_client import BooksTimeout, BooksUnavailable, HttpTransport


class Slow(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        time.sleep(1)

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def address(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setattr(books_client, "TIMEOUT_SECONDS", 0.2)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_slow_answer_is_not_reported_as_stopped(address: str) -> None:
    with pytest.raises(BooksTimeout) as raised:
        HttpTransport(address).get("/health")
    assert (raised.value.status, raised.value.code) == (504, "books_timeout")
    assert "起動しているか" not in raised.value.title


def test_stopped_service_is_unavailable(address: str) -> None:
    closed = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    port = closed.server_port
    closed.server_close()
    with pytest.raises(BooksUnavailable) as raised:
        HttpTransport(f"http://127.0.0.1:{port}").get("/health")
    assert raised.value.code == "books_unavailable"
