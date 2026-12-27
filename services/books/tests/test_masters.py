from typing import Any

import pytest
from books.domain.chart import ACCOUNTS, HINTS
from conftest import SETTINGS, Api


def test_initial_accounts_and_added_account(api: Api) -> None:
    accounts = {a["code"]: a for a in api.get("/accounts")["items"]}
    assert accounts["ordinary_deposit"]["report_line_name"] == "その他の預金"
    assert accounts["owner_draw"]["system_role"] == "OWNER_DRAW"
    assert accounts["meetings"]["report_line_name"] == "経費の追加"
    assert (accounts["meetings"]["is_common"], accounts["cash"]["is_common"]) == (True, False)
    created = api.post(
        "/accounts",
        {
            "code": "training",
            "name": "研修費",
            "report_line": "EXPENSE_EXTRA",
            "default_tax_category": "purchase_taxable_standard",
        },
    )
    assert created["category"] == "EXPENSE"
    codes = [a["code"] for a in api.get("/accounts")["items"]]
    assert codes.index("training") > codes.index("fees")


@pytest.mark.parametrize(
    ("patch", "status", "code"),
    [
        ({"report_line": "CASH"}, 422, "category_mismatch"),
        ({"report_line": "NOTHING"}, 422, "unknown_report_line"),
        ({"name": "現金"}, 409, "account_exists"),
        ({"name": None}, 422, "invalid_account"),
        ({"default_tax_category": "nothing"}, 422, "unknown_tax_category"),
    ],
)
def test_invalid_account_changes(api: Api, patch: Any, status: int, code: str) -> None:
    assert api.patch("/accounts/books", patch, status)["code"] == code


def test_inactive_account_cannot_be_used(api: Api) -> None:
    api.patch("/accounts/books", {"is_active": False})
    body = {
        "entry_date": "2026-04-10",
        "lines": [
            {"side": "DEBIT", "account_code": "books", "amount": 1},
            {"side": "CREDIT", "account_code": "cash", "amount": 1},
        ],
    }
    assert api.post("/journal-entries", body, 422)["code"] == "unknown_account"
    problem = api.patch("/accounts/owner_draw", {"is_active": False}, 409)
    assert problem["code"] == "account_in_use"


def test_partner_aliases_and_registrations(api: Api) -> None:
    partner = api.post(
        "/partners", {"name": "架空商事", "aliases": ["ｶ)ｶｸｳｼﾖｳｼﾞ", "カクウショウジ"]}
    )
    assert partner["aliases"] == ["ｶ)ｶｸｳｼﾖｳｼﾞ"]
    problem = api.post("/partners", {"name": "別の会社", "aliases": ["カクウシヨウジ"]}, 409)
    assert problem["code"] == "alias_exists"
    registration = {"registration_no": "T1234567890123", "valid_from": "2026-01-01"}
    body = {"invoice_registrations": [registration, {**registration, "valid_from": "2026-06-01"}]}
    problem = api.patch(f"/partners/{partner['id']}", body, 422)
    assert problem["code"] == "period_overlap"
    changed = api.patch(f"/partners/{partner['id']}", {"address": "架空県"})
    assert (changed["address"], changed["aliases"]) == ("架空県", ["ｶ)ｶｸｳｼﾖｳｼﾞ"])


def test_rule_can_be_changed_and_stopped(api: Api) -> None:
    rule = api.post(
        "/posting-rules",
        {"name": "電気", "counterparty_pattern": "ｶｸｳ ﾃﾞﾝﾘﾖｸ", "account_code": "utilities"},
    )
    assert rule["counterparty_pattern"] == "カクウデンリヨク"
    changed = api.patch(f"/posting-rules/{rule['id']}", {"auto_post": True, "min_amount": 100})
    assert (changed["auto_post"], changed["min_amount"]) == (True, 100)
    problem = api.patch(f"/posting-rules/{rule['id']}", {"max_amount": 10}, 422)
    assert problem["code"] == "invalid_rule"
    assert not api.patch(f"/posting-rules/{rule['id']}", {"is_active": False})["is_active"]


def test_years_are_created_in_order_with_copied_settings(empty: Api) -> None:
    problem = empty.post("/fiscal-years", {"year": 2026}, 422)
    assert problem["code"] == "invalid_setting"
    first = {
        "year": 2026,
        "settings": SETTINGS,
        "book_start_date": "2026-05-01",
        "is_opening_year": True,
    }
    created = empty.post("/fiscal-years", first)
    assert (created["is_first"], created["is_opening_year"]) == (True, True)
    assert empty.post("/fiscal-years", first, 409)["code"] == "year_exists"
    assert empty.post("/fiscal-years", {"year": 2028}, 422)["code"] == "year_not_consecutive"
    second = empty.post("/fiscal-years", {"year": 2027})
    assert second["settings"]["return_type"] == "BLUE"
    assert (second["is_first"], second["book_start_date"]) == (False, "2027-01-01")
    problem = empty.put("/fiscal-years/2027/opening-balances", {"lines": []}, 422)
    assert problem["code"] == "not_first_year"
    early = {
        "entry_date": "2026-04-30",
        "lines": [
            {"side": "DEBIT", "account_code": "cash", "amount": 1},
            {"side": "CREDIT", "account_code": "sales", "amount": 1},
        ],
    }
    assert empty.post("/journal-entries", early, 422)["code"] == "before_book_start"


TAXABLE = {"consumption_tax_method": "SIMPLIFIED", "taxable_from": "2026-01-01"}


@pytest.mark.parametrize(
    "change",
    [
        {"consumption_tax_method": "STANDARD"},
        {"consumption_tax_method": "STANDARD", "taxable_from": "2025-01-01"},
        {"tax_accounting": "EXCLUDED"},
        {"consumption_tax_special_code": "TWENTY_PERCENT"},
        {**TAXABLE, "consumption_tax_special_code": "NOPE"},
        {**TAXABLE, "simplified_category": "TYPE_9"},
    ],
)
def test_invalid_settings(api: Api, change: Any) -> None:
    body = {**SETTINGS, **change}
    assert api.put("/fiscal-years/2026/settings", body, 422)["code"] == "invalid_setting"


def test_source_account_is_not_shared(api: Api, source: Any) -> None:
    body = {
        "name": "別名",
        "nature": "LEDGER",
        "ledger_account_code": "ordinary_deposit",
    }
    assert api.post("/import-sources", body, 409)["code"] == "import_source_exists"
    assert api.post("/import-sources", {**body, "nature": "DETAIL"}, 400)["code"] == (
        "invalid_request"
    )


def test_missing_periods_start_with_the_books(api: Api, source: Any, april: bytes) -> None:
    api.upload(april)
    missing = api.get("/import-sources")["items"][0]["missing_periods"]
    assert missing[0] == {"from": "2026-01-01", "to": "2026-03-31"}


def test_actor_header(api: Api) -> None:
    response = api.client.get("/api/books/v1/accounts", headers={"X-Actor": "system"})
    assert response.status_code == 400


def test_special_rules_are_checked_for_each_year(api: Api) -> None:
    special = {"consumption_tax_special_code": "TWENTY_PERCENT", "simplified_category": "TYPE_5"}
    api.put("/fiscal-years/2026/settings", {**SETTINGS, **TAXABLE, **special})
    copied = api.post("/fiscal-years", {"year": 2027})["settings"]
    assert copied["taxable_from"] == "2027-01-01"
    assert copied["simplified_category"] == "TYPE_5"
    assert copied["consumption_tax_special_code"] is None


def test_only_an_opening_year_can_start_midway(empty: Api) -> None:
    body = {"year": 2026, "settings": SETTINGS, "book_start_date": "2026-05-01"}
    assert empty.post("/fiscal-years", body, 400)["code"] == "invalid_request"


def test_yearly_amounts_are_not_copied(api: Api) -> None:
    settings = {**SETTINGS, "base_period_sales_amount": 9000000}
    api.put("/fiscal-years/2026/settings", settings)
    made = api.post("/fiscal-years", {"year": 2027})
    assert made["settings"]["base_period_sales_amount"] is None


def test_hints_are_for_known_accounts() -> None:
    assert set(HINTS) <= {a.code for a in ACCOUNTS}
