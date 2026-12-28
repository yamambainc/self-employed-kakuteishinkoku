"""OpenAPI の定義と、実際の応答の一致。"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import schemathesis
from books.app import create_app
from books.settings import Settings
from conftest import SETTINGS, Api, MemoryStore, examples
from fastapi.testclient import TestClient
from hypothesis import settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)

CHECKS = [
    not_a_server_error,
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
]


@pytest.fixture(scope="module")
def books_schema(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    root = tmp_path_factory.mktemp("openapi")
    config = Settings(root / "books.sqlite", root / "backup", "http://127.0.0.1:1", "b", "", "")
    store = MemoryStore()
    app = create_app(config, store)
    with TestClient(app) as client:
        Api(client, config, store).post(
            "/fiscal-years", {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-01-01"}
        )
        yield schemathesis.openapi.from_asgi("/api/books/v1/openapi.json", app)


schema = schemathesis.pytest.from_fixture("books_schema")


@schema.parametrize()
@settings(max_examples=examples(30), deadline=None)
def test_responses_match_the_definition(case: schemathesis.Case) -> None:
    case.call_and_validate(checks=CHECKS)


def test_committed_definition_is_current(tmp_path: Path) -> None:
    config = Settings(tmp_path / "books.sqlite", tmp_path, "http://127.0.0.1:1", "b", "", "")
    committed = Path(__file__).parents[3] / "web/src/api/books.openapi.json"
    assert json.loads(committed.read_text()) == create_app(config).openapi()
