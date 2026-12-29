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
from filing.books_client import HttpTransport
from filing.settings import Settings
from hypothesis import settings
from schemathesis.checks import not_a_server_error
from schemathesis.core.failures import FailureGroup
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)
from service_platform.problems import Problem


def no_unexpected_server_error(ctx: Any, response: Any, case: Any) -> bool | None:
    """サーバの誤りが無いこと。

    このテストでは決算サービスにつながらないので、年分があれば、決算を読む操作は決めたとおり
    503 を返す。年分は、作った入力でも増える。このエラーだけを除き、ほかの 5xx は誤りとする。
    """
    if response.status_code == 503 and response.json()["code"] == "books_unavailable":
        return None
    return not_a_server_error(ctx, response, case)


CHECKS = [
    no_unexpected_server_error,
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


def _import_closing(schema: Any) -> None:
    """年分があるときに、決算を取り込む。"""
    operation = schema["/api/filing/v1/filing-years/{year}/closing-imports"]["POST"]
    case = operation.Case(
        path_parameters={"year": 2026},
        headers={"Idempotency-Key": "import-closing"},
        body={"kind": "TRIAL"},
    )
    assert case.call_and_validate(checks=CHECKS).json()["code"] == "books_unavailable"


def test_unreachable_books_is_an_expected_response(filing_schema: Any) -> None:
    _import_closing(filing_schema)


@pytest.mark.parametrize(
    "error", [RuntimeError(), Problem(500, "x", "x"), Problem(503, "other_unavailable", "x")]
)
def test_other_server_errors_are_found(
    filing_schema: Any, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr(HttpTransport, "get", fail)
    with pytest.raises(FailureGroup, match="Server error"):
        _import_closing(filing_schema)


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
