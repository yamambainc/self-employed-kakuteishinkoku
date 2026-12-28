"""証憑の無い経費の扱いと、締めの検査。"""

import sqlite3
from typing import Any

import pytest
from conftest import Api
from sqlalchemy import text

PATH = "/journal-entries/document-handling"
CHECK = "expenses_without_document"
PAPER = {"handling": "PAPER"}
LOST = {"handling": "NONE", "reason": "自動販売機で購入"}


@pytest.fixture
def expense(api: Api) -> str:
    """経費が 1 件だけの、ほかは締められる年分。"""
    api.answer_all()
    return str(api.entry("supplies", "cash", 1000, "2026-04-10")["id"])


def _decide(api: Api, *entry_ids: str, expect: int | None = None, **answer: Any) -> Any:
    return api.post(PATH, {"entry_ids": entry_ids, **answer}, expect)


def _check(api: Api) -> tuple[str, int]:
    items = api.get("/fiscal-years/2026/closing-check")["items"]
    return next((x["status"], x["count"]) for x in items if x["code"] == CHECK)


def _entry(api: Api, entry_id: str) -> tuple[str, str | None]:
    found = api.get(f"/journal-entries/{entry_id}")
    return found["document_status"], found["no_document_reason"]


def _attach(api: Api, entry_id: str) -> tuple[str, str]:
    """証憑と、結び付けの ID。"""
    document = api.document(b"%PDF-1.7 fictional", kind="OTHER")["id"]
    linked = api.post(f"/documents/{document}/links", {"journal_entry_id": entry_id})
    return document, linked["links"][0]["id"]


def test_undecided_expense_stops_the_closing(api: Api, expense: str) -> None:
    assert _check(api) == ("BLOCKER", 1)
    assert _entry(api, expense) == ("UNDECIDED", None)
    problem = api.close(expect=409)
    assert [x["code"] for x in problem["blockers"]] == [CHECK]


@pytest.mark.parametrize("answer", ["ATTACHED", "PAPER", "NONE"])
def test_each_answer_allows_the_closing(api: Api, expense: str, answer: str) -> None:
    if answer == "ATTACHED":
        _attach(api, expense)
    else:
        _decide(api, expense, **(PAPER if answer == "PAPER" else LOST))
    assert _check(api) == ("OK", 0)
    assert _entry(api, expense) == (answer, LOST["reason"] if answer == "NONE" else None)
    # 扱いを決める手伝いをせずに、そのまま締める
    api.post("/fiscal-years/2026/close", {})


def test_only_expenses_in_effect_are_checked(api: Api, expense: str) -> None:
    others = [
        api.entry("cash", "sales", 1, "2026-04-10"),
        api.entry("supplies", "cash", 1, "2026-12-31", kind="ADJUSTMENT"),
    ]
    reversal = api.post(f"/journal-entries/{expense}/reverse", {"reason": "誤り"})
    assert _check(api) == ("OK", 0)
    for entry_id in (expense, reversal["id"], *(x["id"] for x in others)):
        assert _entry(api, entry_id)[0] == "NOT_REQUIRED"
        problem = _decide(api, entry_id, **PAPER, expect=409)
        assert problem["code"] == "document_handling_not_needed"
        assert problem["entry_ids"] == [entry_id]


def test_removing_the_document_returns_to_undecided(api: Api, expense: str) -> None:
    document, link = _attach(api, expense)
    assert _decide(api, expense, **PAPER, expect=409)["code"] == "document_handling_not_needed"
    api.delete(f"/documents/{document}/links/{link}")
    assert _check(api) == ("BLOCKER", 1)
    api.post(f"/documents/{document}/void", {"reason": "別の領収書"})
    assert _entry(api, expense)[0] == "UNDECIDED"
    assert _check(api) == ("BLOCKER", 1)


def test_answer_remains_after_removing_the_document(api: Api, expense: str) -> None:
    _decide(api, expense, **LOST)
    document, link = _attach(api, expense)
    assert _entry(api, expense) == ("ATTACHED", None)
    api.delete(f"/documents/{document}/links/{link}")
    assert _entry(api, expense) == ("NONE", LOST["reason"])
    assert _check(api) == ("OK", 0)


def test_answer_can_be_changed_with_history(api: Api, expense: str) -> None:
    assert _decide(api, expense, **PAPER) == {"changed_count": 1}
    assert _decide(api, expense, **PAPER) == {"changed_count": 0}
    _decide(api, expense, **LOST)
    _decide(api, expense, handling=None)
    assert _entry(api, expense) == ("UNDECIDED", None)
    with api.services.database.read() as c:
        rows = c.execute(
            text(
                "SELECT action, before_json, after_json FROM audit_log "
                "WHERE table_name = 'document_handling' AND row_id = :id ORDER BY rowid"
            ),
            {"id": expense},
        ).all()
    assert [r.action for r in rows] == ["CREATE", "UPDATE", "VOID"]
    assert LOST["reason"] in rows[1].after_json
    assert LOST["reason"] in rows[2].before_json


@pytest.mark.parametrize(
    "answer", [{"handling": "NONE"}, {**LOST, "reason": " "}, {**PAPER, "reason": "x"}, {}]
)
def test_reason_is_required_only_without_a_receipt(
    api: Api, expense: str, answer: dict[str, Any]
) -> None:
    assert _decide(api, expense, **answer, expect=400)["code"] == "invalid_request"


def test_many_entries_are_decided_at_once(api: Api, expense: str) -> None:
    more = [api.entry("books", "cash", n, "2026-04-11")["id"] for n in (100, 200)]
    income = api.entry("cash", "sales", 1, "2026-04-10")["id"]
    # 1 件でも対象でなければ、どれも変えない
    _decide(api, *more, income, **LOST, expect=409)
    _decide(api, *more, "unknown", **LOST, expect=404)
    assert len(api.undocumented()) == 3
    assert _decide(api, *more, **LOST) == {"changed_count": 2}
    assert api.undocumented() == [expense]
    found = api.get("/journal-entries", document_status="NONE")["items"]
    assert [x["no_document_reason"] for x in found] == [LOST["reason"]] * 2


def test_search_agrees_with_the_status_of_each_entry(api: Api, expense: str) -> None:
    """一覧と締めの件数の条件（SQL）と、仕訳の応答の状態が同じになる。"""

    def new(debit: str = "supplies", credit: str = "cash", **extra: Any) -> str:
        return str(api.entry(debit, credit, 100, "2026-05-01", **extra)["id"])

    _decide(api, new(), **PAPER)
    _decide(api, new(), **LOST)
    _attach(api, new())
    _attach(api, new("cash", "sales"))
    new("cash", "sales")
    new(kind="ADJUSTMENT")
    new("cash", "supplies")
    answered, attached, corrected = new(), new(), new()
    _decide(api, answered, **PAPER)
    _attach(api, attached)
    for entry_id in (answered, attached):
        api.post(f"/journal-entries/{entry_id}/reverse", {"reason": "誤り"})
    entry = {
        "entry_date": "2026-05-02",
        "lines": [
            {"side": "DEBIT", "account_code": "books", "amount": 1},
            {"side": "CREDIT", "account_code": "cash", "amount": 1},
        ],
    }
    api.post(f"/journal-entries/{corrected}/correct", {"reason": "科目", "entry": entry})

    expected: dict[str, set[str]] = {}
    for x in api.get("/journal-entries", limit=200)["items"]:
        expected.setdefault(x["document_status"], set()).add(x["id"])
    assert set(expected) == {"NOT_REQUIRED", "ATTACHED", "PAPER", "NONE", "UNDECIDED"}
    for status, ids in expected.items():
        found = api.get("/journal-entries", document_status=status, limit=200)["items"]
        assert {x["id"] for x in found} == ids, status
    assert _check(api) == ("BLOCKER", len(expected["UNDECIDED"]))


def test_correction_keeps_the_answer(api: Api, expense: str) -> None:
    _decide(api, expense, **LOST)
    lines = [
        {"side": "DEBIT", "account_code": "books", "amount": 900},
        {"side": "CREDIT", "account_code": "cash", "amount": 900},
    ]
    body = {"reason": "科目", "entry": {"entry_date": "2026-04-10", "lines": lines}}
    result = api.post(f"/journal-entries/{expense}/correct", body)
    assert _entry(api, result["entry"]["id"]) == ("NONE", LOST["reason"])
    assert _entry(api, expense) == ("NOT_REQUIRED", None)
    assert _check(api) == ("OK", 0)


def test_answer_of_a_closed_year_is_fixed(api: Api, expense: str) -> None:
    _decide(api, expense, **PAPER)
    api.entry("cash", "sales", 1, "2026-04-10")
    api.close()
    assert _decide(api, expense, **LOST, expect=409)["code"] == "year_closed"
    assert _decide(api, expense, handling=None, expect=409)["code"] == "year_closed"
    with sqlite3.connect(api.settings.database_path) as c:
        for sql in (
            "UPDATE document_handling SET actor = 'x'",
            "DELETE FROM document_handling",
            "INSERT INTO document_handling SELECT id, 'PAPER', NULL, 'x', 'x' FROM journal_entry "
            "WHERE id NOT IN (SELECT entry_id FROM document_handling)",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="year_is_closed"):
                c.execute(sql)
    c.close()


def test_year_closed_without_answers_stays_closed(api: Api, expense: str) -> None:
    """検査を加える前に締めた年分は有効のまま。解除すると、締め直す前に扱いを決める。"""
    _decide(api, expense, **PAPER)
    api.close()
    with api.services.database.write() as c:
        c.exec_driver_sql("DROP TRIGGER document_handling_delete_closed_year")
        c.exec_driver_sql("DELETE FROM document_handling")
    assert api.get("/fiscal-years")["items"][0]["state"] == "CLOSED"
    assert api.get("/fiscal-years/2026/snapshots/current")["revision"] == 1
    api.post("/fiscal-years/2026/reopen", {"reason": "直し"})
    assert api.close(expect=409)["blockers"][0]["code"] == CHECK
