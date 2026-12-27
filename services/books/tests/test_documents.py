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
