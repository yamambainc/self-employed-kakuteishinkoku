"""e-Tax のデータの保存と取り出し。"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from filing.etax.builder import read_fields
from filing.etax.procedures import Procedure

YEAR = "/filing-years/2026"
DATA = f"{YEAR}/etax-data/income-tax"


@pytest.fixture
def ready(filled: Any, install: Path) -> Any:
    """スキーマを取り込み、確定できる状態。"""
    services = filled.client.app.state.services
    filled.client.app.state.services = replace(services, schema_dir=install)
    return filled


def _download(api: Any, expect: int = 200, **params: Any) -> Any:
    response = api.client.get(api.prefix + DATA, params=params)
    assert response.status_code == expect, response.text
    return response


def _finalize(api: Any) -> None:
    api.post(f"{YEAR}/finalize", {"acknowledged": []})


def test_finalizing_saves_the_data(ready: Any) -> None:
    assert ready.get(DATA, 409)["code"] == "filing_not_finalized"
    assert ready.post(DATA, None, 409)["code"] == "filing_not_finalized"
    checked = ready.get(DATA, dry_run=True)
    assert (checked["can_export"], checked["problems"]) == (True, [])
    assert checked["empty_fields"] == ["マイナンバー（本人）", "利用者識別番号", "提出年月日"]

    _finalize(ready)
    response = _download(ready)
    assert response.headers["Content-Type"] == "application/xml"
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert response.headers["X-Closing-Status"] == "UP_TO_DATE"
    fields = read_fields(response.content)
    # 転記の一覧の金額が、すべて同じ順で入る
    for report, form in (("income-tax-return", "KOA020"), ("blue-return", "KOA210")):
        pages = ready.get(f"{YEAR}/transcription/{report}")["pages"]
        amounts = [
            x["copy_text"] for p in pages for x in p["lines"] if x["is_amount"] and x["copy_text"]
        ]
        got = [text for (found, _), texts in fields.items() if found == form for text in texts]
        assert sorted(amounts) == sorted(t for t in got if t in set(amounts))
    status = ready.get(f"{YEAR}/reports")["etax"]
    assert (status["is_current"], status["procedure_version"]) == (True, "26.0.0")
    # 同じ版では作り直さない
    assert ready.post(DATA)["document_id"] == status["document_id"]
    assert ready.services.inspect() == {}


def test_data_can_be_saved_after_installing(filled: Any, install: Path) -> None:
    problem = filled.get(DATA, 409, dry_run=True)
    assert problem["code"] == "schema_not_installed"
    assert problem["command"].endswith("python -m filing.schemas install")
    # スキーマが無くても確定でき、控えは保存する
    _finalize(filled)
    listed = filled.get(f"{YEAR}/reports")
    assert all(r["document_id"] for r in listed["reports"])
    assert listed["etax"]["document_id"] is None
    assert filled.get(DATA, 409)["code"] == "report_not_saved"
    assert filled.post(DATA, None, 409)["code"] == "schema_not_installed"

    app = filled.client.app
    app.state.services = replace(app.state.services, schema_dir=install)
    assert filled.post(DATA)["is_current"] is True
    _download(filled)


def test_new_version_needs_another_file(ready: Any, request: pytest.FixtureRequest) -> None:
    _finalize(ready)
    old = ready.get(f"{YEAR}/reports")["etax"]["document_id"]
    later: Procedure = request.getfixturevalue("next_version")
    root = ready.client.app.state.services.schema_dir
    first = next(root.glob("RKO0010-*"))
    first.rename(root / later.directory)
    status = ready.get(f"{YEAR}/reports")["etax"]
    assert (status["document_id"], status["is_current"]) == (old, False)
    made = ready.post(DATA)
    assert (made["procedure_version"], made["is_current"]) == ("26.1.0", True)
    assert made["document_id"] != old


def test_unusable_text_stops_the_data_only(ready: Any) -> None:
    ready.post(f"{YEAR}/filing-inputs", {"type": "BUSINESS", "trade_name": "架空㈱"})
    checked = ready.get(DATA, dry_run=True)
    assert checked["can_export"] is False
    assert checked["problems"][0]["field"] == "屋号"
    _finalize(ready)
    listed = ready.get(f"{YEAR}/reports")
    assert all(r["document_id"] for r in listed["reports"])
    problem = ready.post(DATA, None, 422)
    assert problem["code"] == "schema_validation_failed"
    assert "屋号" in problem["errors"][0]["pointer"]


def test_unfinalizing_hides_the_data(ready: Any) -> None:
    _finalize(ready)
    ready.post(f"{YEAR}/unfinalize", {"reason": "直すため"})
    assert ready.get(DATA, 409)["code"] == "filing_not_finalized"


def test_year_without_a_procedure(ready: Any) -> None:
    ready.post("/filing-years", {"year": 2027})
    path = "/filing-years/2027/etax-data/income-tax"
    assert ready.get(path, 409, dry_run=True)["code"] == "etax_not_supported"
