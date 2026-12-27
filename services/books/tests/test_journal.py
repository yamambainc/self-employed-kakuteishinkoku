from typing import Any

import pytest
from conftest import SETTINGS, Api


def test_entry_gets_defaults_from_the_account(api: Api) -> None:
    entry = api.entry("communication", "ordinary_deposit", 5500, "2026-04-10", description="通信")
    assert entry["entry_no"] == 1
    debit, credit = entry["lines"]
    assert debit["tax_category_code"] == "purchase_taxable_standard"
    assert debit["tax_date"] == "2026-04-10"
    assert debit["tax_amount"] == 500
    assert debit["invoice_status"] == "TRANSITIONAL"
    assert credit["tax_category_code"] is None
    assert api.entry("utilities", "cash", 1, "2026-01-01")["entry_no"] == 2


def test_refund_of_an_expense_is_a_purchase_return(api: Api) -> None:
    entry = api.entry("ordinary_deposit", "supplies", 1100, "2026-04-10")
    assert entry["lines"][1]["tax_category_code"] == "purchase_return_taxable_standard"


def test_invoice_status_follows_the_registration_period(api: Api) -> None:
    partner = api.post(
        "/partners",
        {
            "name": "架空通信",
            "invoice_registrations": [
                {"registration_no": "T1234567890123", "valid_from": "2026-05-01"}
            ],
        },
    )

    def status(day: str) -> str:
        entry = api.post(
            "/journal-entries",
            {
                "entry_date": day,
                "lines": [
                    {
                        "side": "DEBIT",
                        "account_code": "communication",
                        "amount": 1100,
                        "partner_id": partner["id"],
                    },
                    {"side": "CREDIT", "account_code": "cash", "amount": 1100},
                ],
            },
        )
        return str(entry["lines"][0]["invoice_status"])

    assert status("2026-04-30") == "TRANSITIONAL"
    assert status("2026-05-01") == "QUALIFIED"


def _body(day: str = "2026-04-10", **line: Any) -> dict[str, Any]:
    return {
        "entry_date": day,
        "lines": [
            {"side": "DEBIT", "account_code": "supplies", "amount": 100, **line},
            {"side": "CREDIT", "account_code": "cash", "amount": 100},
        ],
    }


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        (_body(amount=99), 422, "unbalanced_entry"),
        (_body(account_code="nothing"), 422, "unknown_account"),
        (_body(partner_id="nobody"), 422, "unknown_account"),
        (_body("2025-12-31"), 422, "year_not_found"),
        (_body(tax_date="2025-12-31"), 422, "tax_date_year_mismatch"),
        (_body(tax_amount=101), 422, "tax_amount_too_large"),
        (_body(tax_category_code="purchase_exempt", tax_amount=1), 422, "tax_not_applicable"),
        (_body(amount="100"), 400, "invalid_request"),
        (_body(amount=100.5), 400, "invalid_request"),
        (_body(amount=0), 400, "invalid_request"),
        (_body(unknown=1), 400, "invalid_request"),
        (_body("2026-02-30"), 400, "invalid_request"),
    ],
)
def test_invalid_entries(api: Api, body: dict[str, Any], status: int, code: str) -> None:
    problem = api.post("/journal-entries", body, status)
    assert problem["code"] == code
    assert problem["errors"]
    assert api.get("/journal-entries")["total"] == 0


def test_white_return_cannot_use_blue_only_accounts(empty: Api) -> None:
    empty.post(
        "/fiscal-years",
        {
            "year": 2026,
            "settings": {**SETTINGS, "return_type": "WHITE"},
            "book_start_date": "2026-01-01",
        },
    )
    body = _body(account_code="family_employee_salaries")
    assert empty.post("/journal-entries", body, 422)["code"] == "not_allowed_by_setting"


def test_correction_keeps_the_history(api: Api) -> None:
    first = api.entry("supplies", "cash", 1000, "2026-04-10")
    result = api.post(
        f"/journal-entries/{first['id']}/correct",
        {"reason": "科目の誤り", "entry": _body(account_code="books")},
    )
    reversal, corrected = result["reversal"], result["entry"]
    assert reversal["kind"] == "REVERSAL"
    assert reversal["entry_date"] == first["entry_date"]
    assert reversal["reverses"]["entry_no"] == 1
    assert [x["side"] for x in reversal["lines"]] == ["CREDIT", "DEBIT"]
    assert corrected["corrects"]["entry_no"] == 1
    assert corrected["reason"] == "科目の誤り"
    before = api.get(f"/journal-entries/{first['id']}")
    assert before["reversed_by"]["entry_no"] == 2
    assert before["corrected_by"]["entry_no"] == 3
    assert not before["is_changeable"]
    assert api.get("/journal-entries", effective_only=True)["total"] == 1

    again = {"reason": "もう一度"}
    path = f"/journal-entries/{first['id']}/reverse"
    assert api.post(path, again, 409)["code"] == "already_reversed"
    path = f"/journal-entries/{reversal['id']}/reverse"
    assert api.post(path, again, 409)["code"] == "already_reversed"


def test_change_requires_a_reason(api: Api) -> None:
    entry = api.entry("supplies", "cash", 1000, "2026-04-10")
    path = f"/journal-entries/{entry['id']}/reverse"
    assert api.post(path, {"reason": ""}, 400)["code"] == "invalid_request"


def test_correction_moves_documents(api: Api) -> None:
    document = api.document(b"%PDF-1.7 a", kind="OTHER")
    entry = api.entry("supplies", "cash", 1000, "2026-04-10", document_ids=[document["id"]])
    result = api.post(
        f"/journal-entries/{entry['id']}/correct", {"reason": "金額", "entry": _body()}
    )
    assert [d["id"] for d in result["entry"]["documents"]] == [document["id"]]


def test_dry_run_saves_nothing(api: Api) -> None:
    preview = api.post("/journal-entries", _body(), 200, params={"dry_run": True})
    assert preview["lines"][0]["tax_amount"] == 9
    assert api.get("/journal-entries")["total"] == 0


def test_idempotency_key(api: Api) -> None:
    headers = {"Idempotency-Key": "same-key-1"}
    first = api.post("/journal-entries", _body(), headers=headers)
    assert api.post("/journal-entries", _body(), headers=headers) == first
    other = _body(memo="違う内容")
    problem = api.post("/journal-entries", other, 409, headers=headers)
    assert problem["code"] == "idempotency_conflict"
    assert api.get("/journal-entries")["total"] == 1


def test_post_requires_an_idempotency_key(api: Api) -> None:
    response = api.client.post("/api/books/v1/journal-entries", json=_body())
    assert response.status_code == 400
    assert response.json()["errors"][0]["pointer"] == "/header/idempotency-key"


def test_search_combines_conditions_and_pages(api: Api) -> None:
    partner = api.post("/partners", {"name": "架空文具"})
    for day in range(1, 8):
        api.post("/journal-entries", _body(f"2026-04-0{day}", partner_id=partner["id"]))
    api.entry("utilities", "ordinary_deposit", 60000, "2026-04-05", description="4 月分 家賃")

    def total(**params: Any) -> int:
        return int(api.get("/journal-entries", **params)["total"])

    assert total() == 8
    assert total(**{"from": "2026-04-03", "to": "2026-04-05"}) == 4
    assert total(min_amount=1000) == 1
    assert total(partner_id=partner["id"], **{"to": "2026-04-02"}) == 2
    assert total(account_code="utilities") == 1
    assert total(account_category="EXPENSE", has_document=False) == 8
    assert total(q="家賃") == 1
    assert total(q="%") == 0
    assert total(actor="client:other") == 0

    seen = []
    cursor = None
    while True:
        params = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = api.get("/journal-entries", **params)
        seen += [(e["entry_date"], e["entry_no"]) for e in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == 8
    assert seen == sorted(seen)
    assert api.get("/journal-entries", 400, cursor="broken")["code"] == "invalid_request"
    assert api.get("/journal-entries", 400, min_amount=2**63)["code"] == "invalid_request"


def test_opening_balances_set_the_capital(api: Api) -> None:
    lines = [
        {"account_code": "ordinary_deposit", "amount": 1_000_000},
        {"account_code": "tools", "amount": 200_000},
        {"account_code": "accrued_liabilities", "amount": 50_000},
    ]
    result = api.put("/fiscal-years/2026/opening-balances", {"lines": lines})
    assert result["capital_amount"] == 1_150_000
    assert result["lines"] == lines
    entry = api.get(f"/journal-entries/{result['entry']['id']}")
    assert (entry["kind"], entry["entry_date"]) == ("OPENING", "2026-01-01")
    assert all(x["tax_category_code"] is None for x in entry["lines"])
    managed = api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "x"}, 409)
    assert managed["code"] == "managed_entry"

    result = api.put("/fiscal-years/2026/opening-balances", {"lines": lines[:1]})
    assert result["capital_amount"] == 1_000_000
    assert api.get("/journal-entries", effective_only=True)["total"] == 1

    wrong = {"lines": [{"account_code": "sales", "amount": 1}]}
    problem = api.put("/fiscal-years/2026/opening-balances", wrong, 422)
    assert problem["code"] == "invalid_opening_balance"


def test_reducing_an_asset_is_not_a_purchase(api: Api) -> None:
    entry = api.entry("depreciation", "tools", 5000, "2026-12-31")
    assert [x["tax_category_code"] for x in entry["lines"]] == ["purchase_out_of_scope", None]
    entry = api.entry("tools", "cash", 110000, "2026-04-10")
    assert entry["lines"][0]["tax_amount"] == 10000


def test_rent_requires_a_tax_category(api: Api) -> None:
    problem = api.post("/journal-entries", _body(account_code="rent"), 422)
    assert problem["code"] == "tax_category_required"
    assert problem["errors"][0]["pointer"] == "/lines/0/tax_category_code"
    home = _body(account_code="rent", tax_category_code="purchase_exempt")
    assert api.post("/journal-entries", home)["lines"][0]["tax_amount"] is None
    rule = {"name": "家賃", "account_code": "rent"}
    assert api.post("/posting-rules", rule, 422)["code"] == "tax_category_required"
