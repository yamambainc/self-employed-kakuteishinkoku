from typing import Any

import pytest
from conftest import Api


@pytest.fixture
def imported(api: Api, source: Any, april: bytes) -> list[Any]:
    api.upload(april)
    return list(api.get("/transactions")["items"])


def _entry(account: str, amount: int, day: str, bank: str = "ordinary_deposit") -> dict[str, Any]:
    return {
        "entry_date": day,
        "lines": [
            {"side": "DEBIT", "account_code": account, "amount": amount},
            {"side": "CREDIT", "account_code": bank, "amount": amount},
        ],
    }


def test_posting_links_the_entry_to_the_source(api: Api, imported: list[Any]) -> None:
    target = imported[0]
    path = f"/transactions/{target['id']}/posting"
    result = api.post(path, {"entry": _entry("communication", 5500, "2026-04-10")})
    assert result["transaction"]["status"] == "posted"
    assert result["transaction"]["entry_accounts"] == ["通信費"]
    assert result["entry"]["transactions"][0]["signed_amount"] == -5500
    assert api.get("/transactions")["counts"] == {"unposted": 6, "posted": 1}
    again = api.post(path, {"entry": _entry("communication", 5500, "2026-04-10")}, 409)
    assert again["code"] == "already_posted"


def test_posting_must_match_the_statement(api: Api, imported: list[Any]) -> None:
    path = f"/transactions/{imported[0]['id']}/posting"
    for entry in (
        _entry("communication", 5400, "2026-04-10"),
        _entry("communication", 5500, "2026-04-10", bank="cash"),
    ):
        problem = api.post(path, {"entry": entry}, 422)
        assert problem["code"] == "source_amount_mismatch"
    assert api.post(path, {}, 400)["code"] == "invalid_request"


def test_reversal_returns_the_transaction_to_unposted(api: Api, imported: list[Any]) -> None:
    path = f"/transactions/{imported[0]['id']}/posting"
    entry = api.post(path, {"entry": _entry("communication", 5500, "2026-04-10")})["entry"]
    api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "誤り"})
    assert api.get(f"/transactions/{imported[0]['id']}")["status"] == "unposted"
    api.post(path, {"entry": _entry("books", 5500, "2026-04-10")})


def test_errors_point_into_the_request(api: Api, imported: list[Any]) -> None:
    path = f"/transactions/{imported[0]['id']}/posting"
    rent = {"entry": _entry("rent", 5500, "2026-04-10")}
    pointers = [e["pointer"] for e in api.post(path, rent, 422)["errors"]]
    assert pointers == ["/entry/lines/0/tax_category_code"]
    entry = api.post(path, {"entry": _entry("books", 5500, "2026-04-10")})["entry"]
    correct = f"/journal-entries/{entry['id']}/correct"
    problem = api.post(correct, {"reason": "科目", **rent}, 422)
    assert problem["errors"][0]["pointer"] == "/entry/lines/0/tax_category_code"


def test_correction_keeps_the_transaction_posted(api: Api, imported: list[Any]) -> None:
    path = f"/transactions/{imported[0]['id']}/posting"
    entry = api.post(path, {"entry": _entry("communication", 5500, "2026-04-10")})["entry"]
    correct = f"/journal-entries/{entry['id']}/correct"
    wrong = {"reason": "金額", "entry": _entry("books", 5400, "2026-04-10")}
    assert api.post(correct, wrong, 422)["code"] == "source_amount_mismatch"
    right = {"reason": "科目", "entry": _entry("books", 5500, "2026-04-10")}
    result = api.post(correct, right)
    transaction = api.get(f"/transactions/{imported[0]['id']}")
    assert transaction["entry"]["id"] == result["entry"]["id"]


def test_existing_entry_is_not_booked_twice(api: Api, imported: list[Any]) -> None:
    manual = api.entry("communication", "ordinary_deposit", 5500, "2026-04-08")
    path = f"/transactions/{imported[0]['id']}"
    candidates = api.get(f"{path}/suggestions")["existing_entry_candidates"]
    assert [c["id"] for c in candidates] == [manual["id"]]
    body = {"entry": _entry("books", 5500, "2026-04-10")}
    problem = api.post(f"{path}/posting", body, 409)
    assert problem["code"] == "possible_duplicate"
    assert problem["entry_ids"] == [manual["id"]]

    api.post(f"{path}/posting", {"existing_entry_id": manual["id"]})
    released = api.post(f"{path}/posting/release")
    assert released["status"] == "unposted"
    assert api.get(f"/journal-entries/{manual['id']}")["reversed_by"] is None

    api.post(f"{path}/posting", {**body, "acknowledged_entry_ids": [manual["id"]]})
    problem = api.post(f"{path}/posting/release", expect=409)
    assert problem["code"] == "entry_created_from_transaction"


def test_suggestions_come_from_rules_documents_and_history(
    api: Api, imported: list[Any], may: bytes
) -> None:
    power = next(t for t in imported if t["amount"] == 8640)
    partner = api.post("/partners", {"name": "架空電力", "default_account_code": "utilities"})
    document = api.document(
        b"%PDF-1.7 power", transaction_date="2026-04-16", amount=8640, partner_id=partner["id"]
    )
    api.post(
        "/posting-rules",
        {"name": "電気", "counterparty_pattern": "ｶｸｳﾃﾞﾝﾘｮｸ", "account_code": "utilities"},
    )
    found = api.get(f"/transactions/{power['id']}/suggestions")["suggestions"]
    assert [s["reason"] for s in found] == ["RULE", "DOCUMENT"]
    assert found[1]["document_ids"] == [document["id"]]
    assert found[0]["lines"] == [
        {
            "side": "DEBIT",
            "account_code": "utilities",
            "amount": 8640,
            "partner_id": None,
            "tax_category_code": None,
            "settles_line_id": None,
            "tax_date": None,
            "invoice_status": None,
        },
        {
            "side": "CREDIT",
            "account_code": "ordinary_deposit",
            "amount": 8640,
            "partner_id": None,
            "tax_category_code": None,
            "settles_line_id": None,
            "tax_date": None,
            "invoice_status": None,
        },
    ]
    entry = {**_entry("utilities", 8640, "2026-04-18"), "document_ids": [document["id"]]}
    api.post(f"/transactions/{power['id']}/posting", {"entry": entry})

    api.upload(may)
    next_month = api.get("/transactions", min_amount=9720, max_amount=9720)["items"][0]
    found = api.get(f"/transactions/{next_month['id']}/suggestions")["suggestions"]
    assert [s["reason"] for s in found] == ["RULE", "HISTORY"]


def _rule(**extra: Any) -> dict[str, Any]:
    return {
        "name": "家賃",
        "direction": "OUT",
        "counterparty_pattern": "カクウフドウサン",
        "account_code": "rent",
        "tax_category_code": "purchase_exempt",
        "auto_post": True,
        **extra,
    }


def test_auto_posting_uses_exactly_one_rule(
    api: Api, source: Any, april: bytes, may: bytes
) -> None:
    rule = api.post("/posting-rules", _rule())
    assert api.upload(april, 200, dry_run=True)["auto_posted_count"] == 1
    assert api.get("/journal-entries")["total"] == 0
    assert api.upload(april)["auto_posted_count"] == 1
    entry = api.get("/journal-entries")["items"][0]
    assert entry["actor"] == f"rule:{rule['id']}"
    assert (entry["amount"], entry["lines"][0]["account_code"]) == (60000, "rent")

    api.post("/posting-rules", _rule(name="別の家賃"))
    assert api.upload(may)["auto_posted_count"] == 0


def test_auto_posting_skips_possible_duplicates(api: Api, source: Any, april: bytes) -> None:
    api.post("/posting-rules", _rule())
    api.entry("owner_draw", "ordinary_deposit", 60000, "2026-04-24")
    assert api.upload(april)["auto_posted_count"] == 0


def test_auto_rule_needs_a_name(api: Api) -> None:
    problem = api.post("/posting-rules", _rule(counterparty_pattern=None), 422)
    assert problem["code"] == "invalid_rule"


# 利用明細


@pytest.fixture
def card(api: Api, source: Any, april: bytes, edit: Any) -> dict[str, Any]:
    """デビットカードの利用明細の代わりに、同じ形式の別の口座を DETAIL として登録する。"""
    content = edit(april, lambda r: r[0].__setitem__(12, "2222222"))
    detected = api.upload(content, 422)["detected"]
    created = api.post(
        "/import-sources",
        {
            "name": "デビットカード",
            "nature": "DETAIL",
            "parent_source_id": source["id"],
            "external_account_hash": detected["external_account_hash"],
        },
    )
    assert api.upload(content)["new_count"] == 7
    return dict(created)


def test_detail_lines_do_not_create_transactions(
    api: Api, imported: list[Any], card: dict[str, Any]
) -> None:
    assert api.get("/transactions")["total"] == 7
    assert api.get("/source-lines", nature="DETAIL", link="unlinked")["total"] == 7


def test_candidates_to_link_are_in_order(
    api: Api, imported: list[Any], card: dict[str, Any]
) -> None:
    line = next(
        x for x in api.get("/source-lines", source_id=card["id"])["items"] if x["amount"] == 8640
    )
    path = f"/source-lines/{line['id']}/link-candidates"
    items = api.get(path)["items"]
    expected = [t for t in imported if t["direction"] == line["direction"]]
    assert {x["transaction"]["id"] for x in items} == {t["id"] for t in expected}
    order = [(abs(x["amount_difference"]), abs(x["days_apart"])) for x in items]
    assert order == sorted(order)
    assert order[0] == (0, 0)

    query = {"from": "2026-04-10", "to": "2026-04-10"}
    near = api.get(path, **query)["items"]
    assert [x["transaction"]["line_date"] for x in near] == ["2026-04-10"] * len(near)
    assert near[0]["days_apart"] == -8
    ledger = imported[0]["ledger_lines"][0]["id"]
    assert api.get(f"/source-lines/{ledger}/link-candidates", 422)["code"] == "not_linkable"


def test_linking_adds_the_shop_name_without_changing_entries(
    api: Api, imported: list[Any], card: dict[str, Any]
) -> None:
    lines = api.get("/source-lines", source_id=card["id"])["items"]
    power = next(x for x in lines if x["amount"] == 8640)
    target = imported[1]
    posting = api.post(
        f"/transactions/{target['id']}/posting", {"entry": _entry("books", 3300, "2026-04-10")}
    )
    result = api.post(f"/source-lines/{power['id']}/link", {"transaction_id": target["id"]})
    assert result["days_apart"] == -8
    assert result["amount_difference"] == 3300 - 8640
    assert result["transaction"]["counterparty"] == power["counterparty"]
    assert result["transaction"]["entry"]["id"] == posting["entry"]["id"]
    again = api.post(f"/source-lines/{power['id']}/link", {"transaction_id": target["id"]}, 409)
    assert again["code"] == "already_linked"

    assert api.post(f"/source-lines/{power['id']}/unlink")["transaction_id"] is None
    assert api.get(f"/transactions/{target['id']}")["detail_lines"] == []


def test_detail_line_can_be_excluded(api: Api, card: dict[str, Any], imported: list[Any]) -> None:
    line = api.get("/source-lines", source_id=card["id"])["items"][0]
    api.post(f"/source-lines/{line['id']}/exclude", {"reason": "私用のカード"})
    assert api.get("/source-lines", nature="DETAIL", link="unlinked")["total"] == 6
    ledger = api.get("/source-lines", nature="LEDGER")["items"][0]
    problem = api.post(f"/source-lines/{ledger['id']}/exclude", {"reason": "x"}, 422)
    assert problem["code"] == "not_excludable"


# 口座間の移動


@pytest.fixture
def savings(api: Api, imported: list[Any], april: bytes, edit: Any) -> dict[str, Any]:
    """もう 1 つの口座。4 月 15 日に 12,000 円の入金がある。"""

    def change(rows: list[list[str]]) -> None:
        rows[0][12] = "3333333"
        del rows[1:4], rows[2:5]
        rows[1][4] = "1"
        rows[-2][1:5] = ["1", "12000", "0", "0"]
        rows[-2][6], rows[-2][7], rows[-1][1] = "1012000", "1", "1"

    content = edit(april, change)
    detected = api.upload(content, 422)["detected"]
    api.post(
        "/import-sources",
        {
            "name": "積立口座",
            "nature": "LEDGER",
            "ledger_account_code": "time_deposit",
            "external_account_hash": detected["external_account_hash"],
        },
    )
    api.upload(content)
    return dict(api.get("/transactions", min_amount=12000, max_amount=12000)["items"][1])


def test_transfer_becomes_one_entry(api: Api, imported: list[Any], savings: dict[str, Any]) -> None:
    out = next(t for t in imported if t["amount"] == 12000)
    found = api.get(f"/transactions/{out['id']}/suggestions")["suggestions"]
    assert (found[0]["reason"], found[0]["other_transaction_id"]) == ("TRANSFER", savings["id"])

    merged = api.post(f"/transactions/{out['id']}/merge", {"other_transaction_id": savings["id"]})
    assert merged["is_merged"]
    assert api.get("/transactions")["total"] == 7
    path = f"/transactions/{out['id']}/posting"
    wrong = {"entry": _entry("cash", 12000, "2026-04-15")}
    assert api.post(path, wrong, 422)["code"] == "source_amount_mismatch"
    entry = api.post(path, {"entry": _entry("time_deposit", 12000, "2026-04-15")})["entry"]
    assert len(entry["transactions"]) == 2
    assert api.post(f"/transactions/{out['id']}/unmerge", expect=409)["code"] == "already_posted"
    api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "やり直し"})
    api.post(f"/transactions/{out['id']}/unmerge")
    assert api.get("/transactions")["total"] == 8


def test_merge_needs_opposite_directions_of_two_accounts(
    api: Api, imported: list[Any], savings: dict[str, Any]
) -> None:
    first, second = imported[0]["id"], imported[1]["id"]
    problem = api.post(f"/transactions/{first}/merge", {"other_transaction_id": second}, 422)
    assert problem["code"] == "same_source"
    income = next(t for t in imported if t["direction"] == "IN")["id"]
    problem = api.post(
        f"/transactions/{income}/merge", {"other_transaction_id": savings["id"]}, 422
    )
    assert problem["code"] == "same_direction"


def test_transfer_posted_on_one_side_is_reported_on_the_other(
    api: Api, imported: list[Any], savings: dict[str, Any]
) -> None:
    out = next(t for t in imported if t["amount"] == 12000)
    entry = {"entry": _entry("time_deposit", 12000, "2026-04-15")}
    posted = api.post(f"/transactions/{out['id']}/posting", entry)["entry"]
    path = f"/transactions/{savings['id']}"
    candidates = api.get(f"{path}/suggestions")["existing_entry_candidates"]
    assert [c["id"] for c in candidates] == [posted["id"]]
    problem = api.post(f"{path}/posting", entry, 409)
    assert (problem["code"], problem["entry_ids"]) == ("possible_duplicate", [posted["id"]])
    merged = api.post(f"{path}/merge", {"other_transaction_id": out["id"]})
    assert (merged["id"], merged["status"]) == (out["id"], "posted")


def test_two_equal_payments_are_not_duplicates(api: Api, imported: list[Any]) -> None:
    for t in imported[1:3]:
        body = {"entry": _entry("supplies", 3300, "2026-04-10")}
        assert t["amount"] == 3300
        api.post(f"/transactions/{t['id']}/posting", body)


def test_entry_must_be_in_the_year_of_the_statement(api: Api, imported: list[Any]) -> None:
    api.post("/fiscal-years", {"year": 2027})
    path = f"/transactions/{imported[0]['id']}/posting"
    body = {"entry": _entry("communication", 5500, "2027-01-04")}
    assert api.post(path, body, 422)["code"] == "entry_date_year_mismatch"
    entry = api.post(path, {"entry": _entry("communication", 5500, "2026-04-10")})["entry"]
    correction = {"reason": "日付", **body}
    problem = api.post(f"/journal-entries/{entry['id']}/correct", correction, 422)
    assert problem["code"] == "entry_date_year_mismatch"


def test_failing_rule_leaves_the_transaction_unposted(api: Api, source: Any, april: bytes) -> None:
    api.post(
        "/posting-rules",
        _rule(account_code="family_employee_salaries", tax_category_code=None),
    )
    white = {"return_type": "WHITE", "consumption_tax_method": "EXEMPT"}
    api.put("/fiscal-years/2026/settings", white)
    result = api.upload(april)
    assert (result["new_count"], result["auto_posted_count"]) == (7, 0)
    assert api.get("/journal-entries")["total"] == 0
    assert api.services.inspect() == {}
