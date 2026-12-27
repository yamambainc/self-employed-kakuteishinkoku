from pathlib import Path

from books.app import create_app
from books.settings import Settings
from fastapi.testclient import TestClient


def test_health_and_unknown_path(tmp_path: Path) -> None:
    app = create_app(
        Settings(tmp_path / "books.sqlite", tmp_path, "http://127.0.0.1:1", "b", "", "")
    )
    client = TestClient(app)
    assert client.get("/api/books/v1/health").json() == {"status": "ok"}
    missing = client.get("/api/books/v1/none")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    assert missing.json()["code"] == "not_found"
