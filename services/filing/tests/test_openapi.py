"""OpenAPI の定義と、実際の応答の一致。"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import schemathesis
from conftest import Api, MemoryStore, examples
from fastapi.testclient import TestClient
from filing.app import PREFIX, create_app
from filing.settings import Settings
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
def filing_schema(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    root = tmp_path_factory.mktemp("openapi")
    config = Settings(
        root / "filing.sqlite",
        root / "backup",
        "http://127.0.0.1:1",
        "http://127.0.0.1:1",
        "b",
        "",
        "",
    )
    store = MemoryStore()
    app = create_app(config, store)
    with TestClient(app) as client:
        api = Api(client, config, store)  # type: ignore[arg-type]
        api.prefix = PREFIX
        api.post("/filing-years", {"year": 2026})
        yield schemathesis.openapi.from_asgi("/api/filing/v1/openapi.json", app)


schema = schemathesis.pytest.from_fixture("filing_schema")


@schema.parametrize()
@settings(max_examples=examples(30), deadline=None)
def test_responses_match_the_definition(case: schemathesis.Case) -> None:
    case.call_and_validate(checks=CHECKS)


def test_committed_definition_is_current(tmp_path: Path) -> None:
    config = Settings(
        tmp_path / "filing.sqlite",
        tmp_path,
        "http://127.0.0.1:1",
        "http://127.0.0.1:1",
        "b",
        "",
        "",
    )
    committed = Path(__file__).parents[3] / "web/src/api/filing.openapi.json"
    assert json.loads(committed.read_text()) == create_app(config).openapi()
