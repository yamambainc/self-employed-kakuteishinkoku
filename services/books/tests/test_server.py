"""uvicorn で起動した実物の動き。"""

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx2

START = """
import uvicorn
from books.app import create_app
from books.settings import Settings
from books.usecase import partners as masters

def broken(ctx, data):
    ctx.connection.exec_driver_sql("INSERT INTO partner (id, name) VALUES (?, ?)", ("x", data.name))

masters.create_partner = broken
uvicorn.run(create_app(Settings.from_env()), host="127.0.0.1", port={port}, log_level="debug")
"""


def _post(url: str) -> httpx2.Response:
    headers = {"Idempotency-Key": "key-secret-1"}
    for _ in range(100):
        try:
            return httpx2.post(url, json={"name": "SECRET-NAME"}, headers=headers)
        except httpx2.ConnectError:
            time.sleep(0.1)
    raise AssertionError("起動しない")


def test_unexpected_error_does_not_log_values(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        **os.environ,
        "BOOKS_DATABASE": str(tmp_path / "books.sqlite"),
        "BACKUP_DIR": str(tmp_path / "backup"),
        "S3_ENDPOINT": "http://127.0.0.1:1",
    }
    log = tmp_path / "log.txt"
    with log.open("w") as out:
        server = subprocess.Popen(
            [sys.executable, "-c", START.format(port=port)], env=env, stdout=out, stderr=out
        )
    try:
        response = _post(f"http://127.0.0.1:{port}/api/books/v1/partners")
        assert response.status_code == 500
        assert response.json()["code"] == "internal_error"
    finally:
        server.terminate()
        server.wait()
    text = log.read_text()
    assert "unexpected error: IntegrityError" in text
    assert "SECRET" not in text
    assert not re.search("Traceback", text)
