from typing import Any

import pytest
from conftest import Api, MemoryStore

PDF = b"%PDF-1.7 fictional"
MAIL = b"From: shop@example.com\r\nTo: me@example.com\r\nSubject: receipt\r\n\r\nhello <script>\r\n"


@pytest.fixture
def partner(api: Api) -> str:
    return str(api.post("/partners", {"name": "架空文具"})["id"])


def _fields(partner: str, **extra: Any) -> dict[str, Any]:
    return {"transaction_date": "2026-04-10", "amount": 3300, "partner_id": partner, **extra}


def test_receipt_requires_the_search_fields(api: Api, store: MemoryStore) -> None:
    problem = api.document(PDF, 422)
    assert problem["code"] == "search_fields_required"
    assert [e["pointer"] for e in problem["errors"]] == [
        "/transaction_date",
        "/amount",
        "/partner_id",
    ]
    assert store.objects == {}
    assert api.document(PDF, kind="OTHER")["transaction_date"] is None


def test_file_is_returned_as_stored(api: Api, partner: str) -> None:
    created = api.document(PDF, **_fields(partner), file_name="領収書 4月.pdf")
    response = api.client.get(f"/api/books/v1/documents/{created['id']}/content")
    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith("inline; filename*=UTF-8''%E9%A0%98")


@pytest.mark.parametrize(
    ("content", "name", "media_type", "preview"),
    [
        (PDF, "a.txt", "application/pdf", True),
        (b"\xff\xd8\xff\xe0 jpeg", "a.jpg", "image/jpeg", True),
        (b"\x89PNG\r\n\x1a\n png", "a.png", "image/png", True),
        (b"\x00\x00\x00\x18ftypheic", "a.heic", "image/heic", False),
        (MAIL, "a.eml", "message/rfc822", False),
        (b"<html><script>alert(1)</script></html>", "a.pdf", "text/plain", False),
        ("日付,金額".encode("cp932"), "a.csv", "text/csv", False),
    ],
)
def test_type_is_decided_by_content(
    api: Api, content: bytes, name: str, media_type: str, preview: bool
) -> None:
    created = api.document(content, kind="OTHER", file_name=name)
    assert (created["media_type"], created["can_preview"]) == (media_type, preview)
    response = api.client.get(f"/api/books/v1/documents/{created['id']}/content")
    placement = response.headers["content-disposition"].split(";")[0]
    assert placement == ("inline" if preview else "attachment")


def test_unknown_and_large_files_are_rejected(api: Api) -> None:
    assert api.document(b"MZ\x00\x01\x02", 422, kind="OTHER")["code"] == "unsupported_file_type"
    assert api.document(b"", 422, kind="OTHER")["code"] == "empty_file"
    large = b"%PDF-1.7" + b"0" * (20 * 1024 * 1024)
    assert api.document(large, 413, kind="OTHER")["code"] == "file_too_large"


def test_search_by_date_amount_and_partner(api: Api, partner: str) -> None:
    other = api.post("/partners", {"name": "架空書店"})["id"]
    api.document(PDF, **_fields(partner))
    api.document(PDF, **_fields(other, amount=5500, transaction_date="2026-05-01"))

    def total(**params: Any) -> int:
        return int(api.get("/documents", **params)["total"])

    assert total() == 2
    assert total(partner_id=other) == 1
    assert total(min_amount=3000, max_amount=4000) == 1
    assert total(**{"from": "2026-04-01", "to": "2026-04-30"}, min_amount=5000) == 0
    assert total(linked=False) == 2


def test_link_unlink_and_void(api: Api, partner: str) -> None:
    created = api.document(PDF, **_fields(partner))
    entry = api.entry("supplies", "cash", 3300, "2026-04-10")
    path = f"/documents/{created['id']}"
    linked = api.post(f"{path}/links", {"journal_entry_id": entry["id"]})
    assert linked["links"][0]["entry"]["entry_no"] == 1
    assert api.get("/journal-entries", has_document=True)["total"] == 1
    assert api.post(f"{path}/void", {"reason": "誤り"}, 409)["code"] == "document_linked"

    api.delete(f"{path}/links/{linked['links'][0]['id']}")
    assert api.post(f"{path}/void", {"reason": "二重に登録"})["void_reason"] == "二重に登録"
    assert api.get("/documents")["total"] == 0
    assert api.get("/documents", voided=True)["total"] == 1
    assert api.patch(path, {"amount": 1}, 409)["code"] == "document_voided"
    # 無効にした後も、ファイルは残る
    assert api.client.get(f"/api/books/v1{path}/content").content == PDF


def test_change_of_search_fields_is_recorded(api: Api, partner: str) -> None:
    created = api.document(PDF, **_fields(partner))
    path = f"/documents/{created['id']}"
    assert api.patch(path, {"amount": 3400})["amount"] == 3400
    assert api.patch(path, {"amount": None}, 422)["code"] == "search_fields_required"
    with api.services.database.read() as c:
        row = c.exec_driver_sql(
            "SELECT before_json, after_json, actor FROM audit_log WHERE table_name = 'document'"
        ).one()
    assert '"amount": 3300' in row[0]
    assert '"amount": 3400' in row[1]
    assert row[2] == "ui"


def test_missing_file_is_reported(api: Api, store: MemoryStore) -> None:
    created = api.document(PDF, kind="OTHER")
    store.objects.clear()
    path = f"/documents/{created['id']}/content"
    assert api.get(path, 404)["code"] == "file_missing"
    assert api.services.inspect() == {"missing_document_file": 1}


def test_document_is_free_again_after_the_entry_is_reversed(api: Api, partner: str) -> None:
    created = api.document(PDF, **_fields(partner))
    entry = api.entry("supplies", "cash", 3300, "2026-04-10", document_ids=[created["id"]])
    assert api.get("/documents", linked=False)["total"] == 0
    api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "誤り"})
    assert api.get("/documents", linked=False)["items"][0]["links"] == []
    # 打ち消した仕訳からは、証憑をたどれる
    assert api.get(f"/journal-entries/{entry['id']}")["documents"][0]["id"] == created["id"]


def test_same_file_is_pointed_out(api: Api) -> None:
    first = api.document(PDF, kind="OTHER")
    assert not first["has_same_file"]
    second = api.document(PDF, kind="OTHER")
    assert second["has_same_file"]
    api.post(f"/documents/{second['id']}/void", {"reason": "二重に登録"})
    assert not api.get(f"/documents/{first['id']}")["has_same_file"]


def test_registration_links_an_entry_at_once(api: Api, partner: str) -> None:
    entry = api.entry("supplies", "cash", 3300, "2026-04-10")
    created = api.document(PDF, **_fields(partner), journal_entry_id=entry["id"])
    assert [x["entry"]["id"] for x in created["links"]] == [entry["id"]]
    assert api.get(f"/journal-entries/{entry['id']}")["document_status"] == "ATTACHED"


def test_nothing_is_registered_when_the_entry_cannot_be_linked(
    api: Api, store: MemoryStore, partner: str
) -> None:
    entry = api.entry("supplies", "cash", 3300, "2026-04-10")
    reversal = api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "誤り"})
    for entry_id, status, code in (
        (entry["id"], 409, "already_reversed"),
        (reversal["id"], 409, "already_reversed"),
        ("missing", 404, "not_found"),
    ):
        problem = api.document(PDF, status, **_fields(partner), journal_entry_id=entry_id)
        assert problem["code"] == code
    assert api.get("/documents")["total"] == 0
    assert store.objects == {}


def _candidates(api: Api, **params: Any) -> list[str]:
    return [x["id"] for x in api.get("/journal-entries/document-candidates", **params)["items"]]


def test_candidates_put_undocumented_and_near_entries_first(api: Api, partner: str) -> None:
    def expense(amount: int, day: str, **extra: Any) -> str:
        return str(api.entry("supplies", "cash", amount, day, **extra)["id"])

    near = expense(1000, "2026-04-09")
    far = expense(3300, "2026-08-01")
    paper = expense(2000, "2026-04-10")
    api.post("/journal-entries/document-handling", {"entry_ids": [paper], "handling": "PAPER"})
    sale = api.entry("cash", "sales", 3300, "2026-04-10")["id"]
    attached = expense(3300, "2026-04-11")
    api.document(PDF, **_fields(partner), journal_entry_id=attached)
    undone = expense(3300, "2026-04-10")
    api.post(f"/journal-entries/{undone}/reverse", {"reason": "誤り"})

    # 何も入れなければ、証憑の無い経費を新しい順に
    assert _candidates(api) == [far, near, paper, sale, attached]
    assert _candidates(api, date="2026-04-10") == [near, far, paper, sale, attached]
    # 金額が一致するものは、日付が離れていても上に出す
    assert _candidates(api, amount=3300, date="2026-04-10") == [far, sale, attached, near, paper]
    assert _candidates(api, amount=1100) == [near, far, paper, sale, attached]
    found = api.get("/journal-entries/document-candidates", limit=2)
    assert ([x["id"] for x in found["items"]], found["total"]) == ([far, near], 5)


def test_candidates_are_searched_by_description_and_partner(api: Api, partner: str) -> None:
    pens = api.entry("supplies", "cash", 500, "2026-04-10", description="ペン 100% 再生")["id"]
    lines = [
        {"side": "DEBIT", "account_code": "supplies", "amount": 700, "partner_id": partner},
        {"side": "CREDIT", "account_code": "cash", "amount": 700},
    ]
    ink = api.post("/journal-entries", {"entry_date": "2026-04-10", "lines": lines})["id"]
    assert _candidates(api, q="ペン") == [pens]
    assert _candidates(api, q="0%") == [pens]
    assert _candidates(api, q="架空文具") == [ink]
    assert _candidates(api, q="無い名前") == []


@pytest.mark.parametrize("is_excluded", [False, True])
def test_candidate_amount_matches_a_line_with_tax(api: Api, is_excluded: bool) -> None:
    """手数料を足して払った仕訳も、税抜経理で分けた行も、税込の額で見つける。"""
    if is_excluded:
        settings = api.get("/fiscal-years/2026/settings")
        settings |= {
            "consumption_tax_method": "STANDARD",
            "tax_accounting": "EXCLUDED",
            "taxable_from": "2026-01-01",
            "base_period_sales_amount": 12_000_000,
        }
        api.put("/fiscal-years/2026/settings", settings)
    lines = [
        {"side": "DEBIT", "account_code": "supplies", "amount": 11000},
        {"side": "DEBIT", "account_code": "fees", "amount": 440},
        {"side": "CREDIT", "account_code": "cash", "amount": 11440},
    ]
    paid = api.post("/journal-entries", {"entry_date": "2026-01-10", "lines": lines})["id"]
    other = api.entry("supplies", "cash", 10000, "2026-12-01")["id"]
    for amount in (11000, 440, 11440):
        assert _candidates(api, amount=amount, date="2026-12-01") == [paid, other]
    # 分けた消費税の額とは比べない
    assert _candidates(api, amount=1000, date="2026-12-01") == [other, paid]


MATCH = "/journal-entries/document-match"


def test_match_prefers_the_first_amount_and_the_total(api: Api) -> None:
    lines = [
        {"side": "DEBIT", "account_code": "supplies", "amount": 2800},
        {"side": "DEBIT", "account_code": "fees", "amount": 440},
        {"side": "CREDIT", "account_code": "cash", "amount": 3240},
    ]
    body = {"entry_date": "2026-04-10", "lines": lines}
    by_line = api.post("/journal-entries", body)["id"]
    found = api.get(MATCH, amount=2800, date="2026-04-10")
    assert (found["entry"]["id"], found["amount"]) == (by_line, 2800)
    assert (found["matched_by"], found["other_count"]) == ("LINE", 0)
    # 先頭でない金額は、手数料などの行の額とは照らさない
    assert api.get(MATCH, amount=[3300, 2800, 440], date="2026-04-10")["entry"] is None
    # 日付が離れていても、合計の一致を優先する
    total = api.entry("supplies", "cash", 2800, "2026-06-09")["id"]
    found = api.get(MATCH, amount=[3300, 2800], date="2026-04-10")
    assert (found["entry"]["id"], found["matched_by"], found["other_count"]) == (total, "TOTAL", 0)
    found = api.get(MATCH, amount=2800, date="2026-04-10")
    assert (found["entry"]["id"], found["matched_by"], found["other_count"]) == (total, "TOTAL", 1)
    # 先頭の金額なら、日付が離れていても選ぶ
    first = api.entry("supplies", "cash", 3300, "2026-12-01")["id"]
    assert api.get(MATCH, amount=[3300, 2800], date="2026-04-10")["entry"]["id"] == first
    assert api.get(MATCH, amount=999) == {
        "entry": None,
        "amount": None,
        "matched_by": None,
        "other_count": 0,
        "unavailable": None,
    }
    assert api.get(MATCH, 400, amount=[1, 2, 3, 4])["code"] == "invalid_request"


def test_match_prefers_undocumented_expenses_within_sixty_days(api: Api) -> None:
    def match(day: str | None) -> str:
        return str(api.get(MATCH, amount=3300, **({"date": day} if day else {}))["entry"]["id"])

    expense = api.entry("supplies", "cash", 3300, "2026-03-31")["id"]
    payment = api.entry("cash", "owner_contribution", 3300, "2026-06-01")["id"]
    assert match("2026-05-30") == expense
    assert match("2026-05-31") == payment
    # 取引日が読めなければ、経費を優先する
    assert match(None) == expense
    near = api.entry("supplies", "cash", 3300, "2026-05-20")["id"]
    assert match("2026-05-30") == near
    assert match(None) == near


def test_match_tells_why_no_entry_can_be_chosen(api: Api, partner: str) -> None:
    entry = api.entry("supplies", "cash", 3300, "2026-04-10")["id"]
    undone = api.entry("supplies", "cash", 4400, "2026-04-10")["id"]
    api.post(f"/journal-entries/{undone}/reverse", {"reason": "誤り"})
    api.document(PDF, **_fields(partner), journal_entry_id=entry)
    found = api.get(MATCH, amount=3300)
    assert (found["entry"], found["unavailable"]) == (None, "HAS_DOCUMENT")
    assert api.get(MATCH, amount=4400)["unavailable"] is None
    # ほかの金額の仕訳が選べれば、理由は要らない
    other = api.entry("supplies", "cash", 2800, "2026-04-10")["id"]
    found = api.get(MATCH, amount=[3300, 2800], date="2026-04-10")
    assert (found["entry"]["id"], found["unavailable"]) == (other, None)


def test_match_skips_entries_in_a_closed_year(api: Api) -> None:
    api.entry("supplies", "cash", 3300, "2026-04-10")
    api.answer_all()
    api.keep_receipts_on_paper()
    api.close()
    found = api.get(MATCH, amount=3300)
    assert (found["entry"], found["unavailable"]) == (None, "YEAR_CLOSED")


def test_match_finds_a_free_entry_among_many(api: Api, partner: str) -> None:
    for _ in range(55):
        api.entry("supplies", "cash", 500, "2026-10-01")
    sale = api.entry("cash", "sales", 500, "2026-04-10")["id"]
    found = api.get(MATCH, amount=500, date="2026-04-11")
    assert (found["entry"]["id"], found["other_count"]) == (sale, 55)


@pytest.mark.parametrize(
    ("day", "is_matched"),
    [
        ("2026-04-02", False),
        ("2026-04-03", True),
        ("2026-06-09", True),
        ("2026-06-10", False),
    ],
)
def test_other_amounts_match_only_near_entries(api: Api, day: str, is_matched: bool) -> None:
    """証憑の日付の 7 日前から 60 日後まで。"""
    entry = api.entry("supplies", "cash", 2800, day)["id"]
    found = api.get(MATCH, amount=[3300, 2800], date="2026-04-10")["entry"]
    assert (found and found["id"]) == (entry if is_matched else None)
    # 先頭の金額なら、いつの仕訳でも選ぶ。取引日が無ければ、先頭の金額とだけ照らす
    assert api.get(MATCH, amount=2800, date="2026-04-10")["entry"]["id"] == entry
    assert api.get(MATCH, amount=[3300, 2800])["entry"] is None
