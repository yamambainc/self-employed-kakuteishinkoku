"""決算の取込と、決算サービスとの照合。"""

import sqlite3
from typing import Any

import pytest

IMPORTS = "/filing-years/2026/closing-imports"


@pytest.fixture
def closed(books: Any) -> Any:
    books.answer_all()
    books.close()
    return books


def change(books: Any, amount: int = 1_000) -> None:
    """締めを解除して仕訳を足し、もう一度締める。"""
    books.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    if amount:
        books.entry("supplies", "ordinary_deposit", amount, "2026-06-10")
    books.answer_all()
    books.close()


def test_final_closing_is_imported_after_a_preview(api: Any, closed: Any) -> None:
    status = api.get("/filing-years/2026/closing-status")
    assert (status["status"], status["imported"]) == ("NOT_IMPORTED", None)
    preview = api.import_closing(params={"dry_run": True})
    assert preview["before"] is None
    assert preview["closing"]["figures"] == {
        "revenue_amount": 3_000_000,
        "expense_amount": 100_000,
        "income_before_deductions_amount": 2_900_000,
        "withheld_amount": 0,
    }
    assert api.get("/filing-years/2026")["active_import_id"] is None

    imported = api.import_closing()["closing"]
    assert (imported["kind"], imported["revision"], imported["trial_notes"]) == ("FINAL", 1, [])
    assert api.get("/filing-years/2026")["active_import_id"] == imported["id"]
    assert api.status() == "UP_TO_DATE"


def test_status_follows_reopening_and_closing_again(api: Any, closed: Any) -> None:
    api.import_closing()
    closed.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    assert api.status() == "WITHDRAWN"
    closed.close()
    assert api.status() == "UP_TO_DATE_SAME_CONTENT"
    change(closed)
    assert api.status() == "NEWER_AVAILABLE"
    result = api.import_closing()
    before, after = result["before"]["figures"], result["closing"]["figures"]
    assert after["expense_amount"] - before["expense_amount"] == 1_000
    assert api.status() == "UP_TO_DATE"


def test_trial_is_imported_with_notes_and_becomes_outdated(api: Any, books: Any) -> None:
    trial = api.import_closing("TRIAL")["closing"]
    assert (trial["kind"], trial["snapshot_id"], trial["revision"]) == ("TRIAL", None, None)
    assert trial["trial_notes"]
    assert api.status() == "TRIAL_CURRENT"
    books.entry("supplies", "ordinary_deposit", 1, "2026-06-10")
    assert api.status() == "TRIAL_OUTDATED"
    books.answer_all()
    books.close()
    assert api.status() == "FINAL_AVAILABLE"


def test_snapshot_missing_from_books_is_not_shown_as_new(api: Any, closed: Any) -> None:
    api.import_closing()
    path = closed.settings.database_path
    with sqlite3.connect(path) as c:
        for (name,) in c.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'trigger' AND tbl_name = 'closing_snapshot'"
        ).fetchall():
            c.execute(f"DROP TRIGGER {name}")
        c.execute("UPDATE closing_snapshot SET id = 'other'")
    assert api.status() == "NOT_FOUND"


def test_old_version_is_rejected(api: Any, closed: Any) -> None:
    old = api.get("/filing-years/2026/closing-status")["available"]["snapshot_id"]
    change(closed)
    problem = api.post(IMPORTS, {"kind": "FINAL", "snapshot_id": old}, 409)
    assert problem["code"] == "snapshot_not_current"


def test_closing_is_kept_when_books_is_down(api: Any, closed: Any) -> None:
    api.import_closing()
    body = {"kind": "FINAL", "snapshot_id": "x"}
    api.transport.is_down = True
    status = api.get("/filing-years/2026/closing-status")
    assert (status["status"], status["available"]) == ("UNKNOWN", None)
    assert status["imported"]["revision"] == 1
    assert api.post(IMPORTS, body, 503)["code"] == "books_unavailable"


def test_same_key_imports_once_even_if_books_is_down(api: Any, closed: Any) -> None:
    snapshot = api.get("/filing-years/2026/closing-status")["available"]["snapshot_id"]
    body = {"kind": "FINAL", "snapshot_id": snapshot}
    headers = {"Idempotency-Key": "same-key-1"}
    first = api.post(IMPORTS, body, headers=headers)
    api.transport.is_down = True
    assert api.post(IMPORTS, body, headers=headers) == first


def test_changed_content_is_rejected(
    api: Any, closed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    get = api.transport.get

    def tampered(path: str) -> Any:
        reply = get(path)
        if not path.endswith("/content"):
            return reply
        return type(reply)(200, reply.body.replace(b"3000000", b"3000001"))

    monkeypatch.setattr(api.transport, "get", tampered)
    snapshot = api.get("/filing-years/2026/closing-status")["available"]["snapshot_id"]
    problem = api.post(IMPORTS, {"kind": "FINAL", "snapshot_id": snapshot}, 409)
    assert problem["code"] == "snapshot_hash_mismatch"


def test_trial_that_books_cannot_make_reports_the_reason(api: Any, books: Any) -> None:
    api.post("/filing-years", {"year": 2027})
    problem = api.post("/filing-years/2027/closing-imports", {"kind": "TRIAL"}, 409)
    assert problem["code"] == "trial_not_available"


def test_version_is_required_only_for_final(api: Any) -> None:
    api.post(IMPORTS, {"kind": "FINAL"}, 400)
    api.post(IMPORTS, {"kind": "TRIAL", "snapshot_id": "x"}, 400)
