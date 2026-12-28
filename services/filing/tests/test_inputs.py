"""申告情報、証明書のファイル、前年までの損失。"""

import json
from typing import Any

import pytest

INPUTS = "/filing-years/2026/filing-inputs"
PENSION = {
    "type": "DEDUCTION",
    "kind": "SOCIAL_INSURANCE",
    "payee_name": "国民年金",
    "amount": 213_810,
}
CHILD = {"type": "FAMILY", "name": "架空 花子", "relation": "OTHER", "birth_date": "2015-04-01"}
TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空 太郎",
    "name_kana": "カクウ タロウ",
    "postal_code": "100-0000",
    "address": "東京都千代田区架空町1-2-3",
    "birth_date": "1990-01-01",
    "tax_office": "麹町",
}


@pytest.mark.parametrize("code", ["100-0000", "1000000"])
def test_postal_code_may_omit_the_hyphen(api: Any, code: str) -> None:
    made = api.post(INPUTS, {**TAXPAYER, "postal_code": code})["items"][0]
    assert made["input"]["postal_code"] == "100-0000"


def test_input_is_registered_changed_and_deleted(api: Any) -> None:
    made = api.post(INPUTS, PENSION)["items"][0]
    assert made["input"]["amount"] == 213_810
    path = f"{INPUTS}/{made['id']}"
    changed = api.put(path, {**PENSION, "amount": 1})["items"][0]
    assert (changed["id"], changed["input"]["amount"]) == (made["id"], 1)
    assert api.put(path, CHILD, 422)["code"] == "invalid_input"
    assert api.delete(path)["items"] == []
    assert api.delete(path, 404)["code"] == "not_found"


@pytest.mark.parametrize(
    "body",
    [
        {**PENSION, "amount": 0},
        {**PENSION, "payee_name": ""},
        {**PENSION, "disability": "GENERAL"},
        {"type": "DEDUCTION", "kind": "DONATION", "payee_name": "架空町", "amount": 1},
        {"type": "DEDUCTION", "kind": "SINGLE_PARENT", "amount": 1},
        {"type": "DEDUCTION", "kind": "WORKING_STUDENT"},
        {"type": "DEDUCTION", "kind": "DISABLED"},
        {**CHILD, "worked_months": 3},
        {"type": "OTHER_INCOME", "kind": "TRANSFER", "revenue_amount": 1},
        {"type": "OTHER_INCOME", "kind": "DIVIDEND", "payer_name": "架空", "revenue_amount": 1},
    ],
)
def test_items_must_fit_the_kind(api: Any, body: Any) -> None:
    api.put("/filing-years/2026/settings", {"income_kinds": ["TRANSFER", "DIVIDEND"]})
    api.post(INPUTS, body, 400)


@pytest.mark.parametrize(
    ("body", "number"),
    [
        ({**CHILD, "name": "架空 花子 1234 5678 9012"}, "5678 9012"),
        ({**CHILD, "address": "123456789012"}, "56789012"),
        ({**PENSION, "payee_name": "１２３４５６７８９０１２"}, "５６７８９０１２"),
        ({"type": "BUSINESS", "special_circumstances": "番号 1234-5678-9012"}, "5678-9012"),
    ],
)
def test_my_number_is_not_saved(api: Any, body: Any, number: str) -> None:
    problem = api.post(INPUTS, body, 400)
    assert "マイナンバー" in problem["errors"][0]["detail"]
    assert "Value error" not in problem["errors"][0]["detail"]
    database = api.settings.database_path
    files = [database, database.with_name(database.name + "-wal")]
    saved = b"".join(f.read_bytes() for f in files if f.exists())
    # 4 桁だけで探すと、ID の乱数に偶然に一致することがある
    for text in (number, "56789012"):
        assert text.encode() not in saved
        assert json.dumps(text).strip('"').encode() not in saved


def test_single_items_cannot_be_registered_twice(api: Any) -> None:
    for body in (TAXPAYER, {"type": "PREPAYMENT", "amount": 0}):
        api.post(INPUTS, body)
        assert api.post(INPUTS, body, 409)["code"] == "input_exists"
    api.post(INPUTS, {"type": "DEDUCTION", "kind": "WIDOW"})
    problem = api.post(INPUTS, {"type": "DEDUCTION", "kind": "SINGLE_PARENT"}, 422)
    assert problem["code"] == "invalid_input"


def test_income_kind_must_be_selected(api: Any) -> None:
    salary = {
        "type": "OTHER_INCOME",
        "kind": "SALARY",
        "payer_name": "架空商事",
        "revenue_amount": 100,
        "withheld_amount": 1,
    }
    assert api.post(INPUTS, salary, 422)["code"] == "income_kind_not_selected"
    api.put("/filing-years/2026/settings", {"income_kinds": ["SALARY"]})
    api.post(INPUTS, salary)
    problem = api.put("/filing-years/2026/settings", {"income_kinds": []}, 409)
    assert (problem["code"], problem["kinds"]) == ("income_kind_in_use", ["SALARY"])


def test_next_year_copies_people_but_not_amounts(api: Any) -> None:
    api.post(INPUTS, TAXPAYER)
    api.post(INPUTS, PENSION)
    api.post(
        INPUTS,
        {**CHILD, "income_amount": 0, "disability": "GENERAL", "address": "架空市"},
    )
    business = {"trade_name": "架空開発", "special_circumstances": "引っ越した"}
    api.post(INPUTS, {"type": "BUSINESS", **business, "revenue_two_years_ago_amount": 5})
    api.post("/filing-years", {"year": 2027})
    copied = {
        i["input"]["type"]: i["input"] for i in api.get("/filing-years/2027/filing-inputs")["items"]
    }
    assert set(copied) == {"TAXPAYER", "FAMILY", "BUSINESS"}
    assert (copied["FAMILY"]["name"], copied["FAMILY"]["income_amount"]) == ("架空 花子", None)
    assert (copied["FAMILY"]["disability"], copied["FAMILY"]["address"]) == ("NONE", None)
    assert copied["BUSINESS"]["trade_name"] == "架空開発"
    assert copied["BUSINESS"]["special_circumstances"] == ""
    assert copied["BUSINESS"]["revenue_two_years_ago_amount"] is None


def attach(api: Any, target: dict[str, str], expect: int | None = None) -> Any:
    return api.call(
        "POST",
        "/documents",
        expect,
        files={"file": ("nenkin.pdf", b"%PDF-1.7 x")},
        data={"received_as": "ELECTRONIC", **target},
    )


def test_certificate_is_attached_and_kept_after_deleting(api: Any) -> None:
    made = api.post(INPUTS, PENSION)["items"][0]
    document = attach(api, {"filing_input_id": made["id"]})
    listed = api.get(INPUTS)["items"][0]["documents"]
    assert listed == [
        {"id": document["id"], "file_name": "nenkin.pdf", "can_preview": True, "file_lost_at": None}
    ]
    content = api.client.get(f"{api.prefix}/documents/{document['id']}/content")
    assert content.content == b"%PDF-1.7 x"
    void = f"/documents/{document['id']}/void"
    assert api.post(void, {"reason": "x"}, 409)["code"] == "document_linked"

    api.delete(f"{INPUTS}/{made['id']}")
    assert api.get("/documents")["items"][0]["links"] == []
    assert api.post(void, {"reason": "x"})["voided_at"]
    assert api.get("/documents")["items"] == []
    attach(api, {"filing_input_id": "missing"}, 404)


def test_unpaid_withholding_is_within_the_closing(api: Any, books: Any) -> None:
    partner = books.post("/partners", {"name": "架空商事"})["id"]
    books.post(
        "/invoices",
        {
            "partner_id": partner,
            "invoice_no": "A-1",
            "accrual_date": "2026-12-31",
            "total_amount": 100_000,
            "withholding_amount": 10_210,
            "sales_lines": [{"amount": 100_000}],
        },
    )
    api.import_closing("TRIAL")
    [found] = api.get(INPUTS)["withholdings"]
    assert (found["withheld_amount"], found["unpaid_amount"]) == (10_210, 10_210)
    body = {"type": "UNPAID_WITHHOLDING", "partner_ref": partner, "remaining_amount": 0}
    assert api.post(INPUTS, {**body, "remaining_amount": 10_211}, 422)["code"] == "invalid_input"
    assert api.post(INPUTS, {**body, "partner_ref": "x"}, 422)["code"] == "invalid_input"
    api.post(INPUTS, body)
    confirm = "/filing-years/2026/confirmations"
    answers = api.post(confirm, {"code": "UNPAID_WITHHOLDING", "answer": "YES"})["items"]
    assert {i["code"]: i["answer"] for i in answers}["UNPAID_WITHHOLDING"] == "YES"
    # 決算の源泉徴収が変わったら、確かめ直す
    books.entry("supplies", "ordinary_deposit", 1, "2026-06-01")
    assert api.import_closing("TRIAL")["invalidated"] == []
    books.post(
        "/invoices",
        {
            "partner_id": partner,
            "invoice_no": "A-2",
            "accrual_date": "2026-12-31",
            "total_amount": 100_000,
            "withholding_amount": 10_210,
            "sales_lines": [{"amount": 100_000}],
        },
    )
    assert api.import_closing("TRIAL")["invalidated"] == ["UNPAID_WITHHOLDING"]


LOSS = {
    "origin_year": 2025,
    "kind": "NET_LOSS",
    "origin_return_type": "BLUE",
    "amount": 500_000,
}


def test_past_loss_is_registered_with_its_last_year(api: Any) -> None:
    [made] = api.post("/loss-carryovers", LOSS)["items"]
    assert (made["remaining_amount"], made["last_year"]) == (500_000, 2028)
    assert api.post("/loss-carryovers", LOSS, 409)["code"] == "loss_exists"
    attach(api, {"loss_carryover_id": made["id"]})
    assert api.get("/loss-carryovers")["items"][0]["documents"][0]["file_name"] == "nenkin.pdf"
    assert api.delete(f"/loss-carryovers/{made['id']}")["items"] == []
    white = {**LOSS, "origin_return_type": "WHITE"}
    assert api.post("/loss-carryovers", white, 422)["code"] == "invalid_loss"
