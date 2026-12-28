"""請求、消込、源泉徴収税額の集計、未決済の負債。"""

import csv
import io
from typing import Any

import pytest
from books.store import integrity
from books.types.partners import PartnerInput
from books.types.receivables import InvoiceInput, SalesLine
from books.types.settlements import AllocationInput, SettlementInput
from books.types.values import VoidInput
from books.usecase import receivables, settlements
from books.usecase.context import Context
from conftest import Api
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from test_properties import SHARED


@pytest.fixture
def partner(api: Api) -> str:
    return str(api.post("/partners", {"name": "架空商事", "aliases": ["カクウシヨウジ"]})["id"])


def _invoice(partner: str, **extra: Any) -> dict[str, Any]:
    amount = extra.pop("amount", 110000)
    return {
        "partner_id": partner,
        "invoice_no": "A-003",
        "accrual_date": "2026-03-31",
        "total_amount": amount,
        "withholding_amount": 10210,
        "sales_lines": [{"account_code": "sales", "amount": amount}],
        **extra,
    }


@pytest.fixture
def invoice(api: Api, partner: str) -> Any:
    return api.post("/invoices", _invoice(partner))


@pytest.fixture
def receipt(api: Api, source: Any, april: bytes) -> Any:
    """4 月 30 日の、98,790 円の入金。"""
    api.upload(april)
    return next(t for t in api.get("/transactions")["items"] if t["direction"] == "IN")


def _lines(entry: Any) -> list[tuple[str, str, int]]:
    return [(x["side"], x["account_code"], x["amount"]) for x in entry["lines"]]


def _settle(api: Api, invoice: Any, expect: int | None = None, **values: Any) -> Any:
    amounts = {
        k: values.pop(k)
        for k in ("cash_amount", "withholding_amount", "fee_amount", "bad_debt_amount")
        if k in values
    }
    return api.post(
        "/settlements",
        {
            "settled_on": "2026-04-30",
            "allocations": [{"invoice_id": invoice["id"], **amounts}],
            **values,
        },
        expect,
    )


FULL = {"cash_amount": 98790, "withholding_amount": 10210, "fee_amount": 1000}


def test_invoice_posts_the_sale(api: Api, invoice: Any) -> None:
    assert invoice["balance_amount"] == 110000
    entry = api.get(f"/journal-entries/{invoice['entry']['id']}")
    assert _lines(entry) == [
        ("DEBIT", "accounts_receivable", 110000),
        ("CREDIT", "sales", 110000),
    ]
    assert entry["managed_by"] == {"kind": "INVOICE", "id": invoice["id"]}
    assert not entry["is_changeable"]
    problem = api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "x"}, 409)
    assert (problem["code"], problem["managed_by"]) == (
        "managed_entry",
        f"/invoices/{invoice['id']}",
    )


def test_receipt_settles_the_invoice(api: Api, invoice: Any, receipt: Any) -> None:
    found = api.get(f"/transactions/{receipt['id']}/settlement-suggestions")
    assert found["partner_id"] == invoice["partner_id"]
    assert found["candidates"][0] == {
        "partner_id": invoice["partner_id"],
        "partner_name": "架空商事",
        "allocations": [
            {
                "invoice_id": invoice["id"],
                "invoice_no": "A-003",
                "accrual_date": "2026-03-31",
                **FULL,
            }
        ],
        "has_fee": True,
        "is_name_matched": True,
    }
    suggestions = api.get(f"/transactions/{receipt['id']}/suggestions")["suggestions"]
    assert suggestions[0]["reason"] == "SETTLEMENT"

    receipts = api.get("/settlements/receipts")["items"]
    assert [x["id"] for x in receipts] == [receipt["id"]]

    result = _settle(api, invoice, transaction_id=receipt["id"], **FULL)
    assert api.get("/settlements/receipts")["items"] == []
    assert _lines(result["entry"]) == [
        ("DEBIT", "ordinary_deposit", 98790),
        ("DEBIT", "owner_draw_withholding", 10210),
        ("DEBIT", "fees", 1000),
        ("CREDIT", "accounts_receivable", 110000),
    ]
    assert result["invoices"][0]["balance_amount"] == 0
    assert api.get(f"/transactions/{receipt['id']}")["status"] == "posted"
    problem = api.post(f"/journal-entries/{result['entry']['id']}/reverse", {"reason": "x"}, 409)
    assert problem["code"] == "managed_entry"
    assert api.services.inspect() == {}

    # 消込の日より前の残高は、変わらない
    before = api.get("/invoices", as_of="2026-04-29")
    assert (before["total_balance"], before["ledger_balance"]) == (110000, 110000)
    after = api.get("/invoices", as_of="2026-04-30", open_only=True)
    assert (after["items"], after["total_balance"], after["ledger_balance"]) == ([], 0, 0)

    # 取り消すと、請求の残高と、未仕訳の取引に戻る
    void = f"/settlements/{result['settlement']['id']}/void"
    undone = api.post(void, {"reason": "割り当ての誤り"})
    assert undone["invoices"][0]["balance_amount"] == 110000
    assert api.get(f"/transactions/{receipt['id']}")["status"] == "unposted"
    assert api.post(void, {"reason": "x"}, 409)["code"] == "already_reversed"
    _settle(api, invoice, transaction_id=receipt["id"], **FULL)
    assert api.services.inspect() == {}


def test_one_receipt_for_many_invoices_and_many_receipts_for_one(
    api: Api, partner: str, invoice: Any, receipt: Any
) -> None:
    second = api.post(
        "/invoices",
        _invoice(partner, invoice_no="A-004", amount=20000, withholding_amount=0),
    )
    result = api.post(
        "/settlements",
        {
            "transaction_id": receipt["id"],
            "settled_on": "2026-04-30",
            "allocations": [
                {"invoice_id": invoice["id"], "cash_amount": 80000},
                {"invoice_id": second["id"], "cash_amount": 15000},
            ],
            "extra_lines": [{"account_code": "advances_received", "amount": 3790}],
        },
    )
    assert {x["balance_amount"] for x in result["invoices"]} == {30000, 5000}
    assert ("CREDIT", "advances_received", 3790) in _lines(result["entry"])
    # 残りを、現金と前受金から受け取る
    _settle(api, second, cash_amount=5000, cash_account_code="cash")
    last = _settle(api, invoice, cash_amount=3790, cash_account_code="advances_received")
    assert last["invoices"][0]["balance_amount"] == 26210
    assert len(last["invoices"][0]["allocations"]) == 2
    assert api.services.inspect() == {}


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ({"cash_amount": 90000}, "cash_amount_mismatch"),
        ({"cash_amount": 98790, "withholding_amount": 11211}, "over_allocated"),
        ({"cash_amount": 98790, "settled_on": "2026-03-30"}, "settled_before_accrual"),
        ({"cash_amount": 98790, "settled_on": "2027-01-04"}, "entry_date_year_mismatch"),
    ],
)
def test_wrong_allocation_is_rejected(
    api: Api, invoice: Any, receipt: Any, values: dict[str, Any], code: str
) -> None:
    api.post("/fiscal-years", {"year": 2027})
    assert _settle(api, invoice, 422, transaction_id=receipt["id"], **values)["code"] == code
    assert api.get(f"/invoices/{invoice['id']}")["balance_amount"] == 110000


def test_wrong_source_of_money_is_rejected(api: Api, invoice: Any, receipt: Any) -> None:
    out = api.get("/transactions")["items"][0]
    problem = _settle(api, invoice, 422, transaction_id=out["id"], cash_amount=out["amount"])
    assert problem["code"] == "not_a_receipt"
    # 明細を取り込む口座では、取引から消し込む
    problem = _settle(api, invoice, 422, cash_account_code="ordinary_deposit", cash_amount=1)
    assert problem["code"] == "invalid_cash_account"
    assert _settle(api, invoice, 400, cash_amount=1)["code"] == "invalid_request"
    _settle(api, invoice, transaction_id=receipt["id"], cash_amount=98790)
    again = _settle(api, invoice, 409, transaction_id=receipt["id"], cash_amount=1)
    assert again["code"] == "already_posted"


def test_registered_receipt_is_not_settled_twice(api: Api, invoice: Any, receipt: Any) -> None:
    entry = api.entry("ordinary_deposit", "sales", 98790, "2026-04-29")
    problem = _settle(api, invoice, 409, transaction_id=receipt["id"], cash_amount=98790)
    assert (problem["code"], problem["entry_ids"]) == ("possible_duplicate", [entry["id"]])
    _settle(
        api,
        invoice,
        transaction_id=receipt["id"],
        cash_amount=98790,
        acknowledged_entry_ids=[entry["id"]],
    )


def test_invoice_is_changed_by_correcting_the_entry(api: Api, partner: str, invoice: Any) -> None:
    path = f"/invoices/{invoice['id']}"
    change = {"total_amount": 88000, "sales_lines": [{"amount": 88000}]}
    changed = api.patch(path, change)
    assert changed["entry"]["entry_no"] == invoice["entry"]["entry_no"] + 2
    assert changed["balance_amount"] == 88000
    entry = api.get(f"/journal-entries/{changed['entry']['id']}")
    assert entry["corrects"]["id"] == invoice["entry"]["id"]
    # 番号と源泉徴収の見込みは、仕訳を変えない
    renamed = api.patch(path, {"invoice_no": "B-1", "withholding_amount": 8168})
    assert renamed["entry"] == changed["entry"]
    assert (renamed["invoice_no"], renamed["withholding_amount"]) == ("B-1", 8168)
    assert api.patch(path, {"total_amount": 9000}, 422)["code"] == "sales_amount_mismatch"
    assert api.patch(path, {"total_amount": 1}, 422)["code"] == "invalid_invoice"
    assert api.patch(path, {"total_amount": None}, 422)["code"] == "invalid_invoice"

    settled = _settle(api, invoice, cash_amount=1000, cash_account_code="cash")
    assert api.patch(path, change | {"accrual_date": "2026-03-30"}, 409)["code"] == (
        "has_settlements"
    )
    assert api.post(f"{path}/void", {"reason": "x"}, 409)["code"] == "has_settlements"
    api.patch(path, {"invoice_no": "B-2"})
    api.post(f"/settlements/{settled['settlement']['id']}/void", {"reason": "x"})
    voided = api.post(f"{path}/void", {"reason": "誤って登録"})
    assert voided["balance_amount"] == 0
    assert api.get("/invoices", as_of="2026-12-31")["items"] == []
    assert api.patch(path, {"invoice_no": "C"}, 409)["code"] == "invoice_voided"
    assert _settle(api, invoice, 409, cash_amount=1, cash_account_code="cash")["code"] == (
        "invoice_voided"
    )
    # 取り消した番号は、もう一度使える
    api.post("/invoices", _invoice(partner, invoice_no="B-2"))
    again = api.post("/invoices", _invoice(partner, invoice_no="B-2"), 409)
    assert again["code"] == "invoice_no_in_use"
    assert api.services.inspect() == {}


def test_opening_invoice_has_no_sale(api: Api, partner: str) -> None:
    body = _invoice(partner, accrual_date="2025-12-20")
    problem = api.post("/invoices", body, 422)
    assert problem["code"] == "sales_before_book_start"
    api.put(
        "/fiscal-years/2026/opening-balances",
        {"lines": [{"account_code": "accounts_receivable", "amount": 110000}]},
    )
    invoice = api.post("/invoices", {**body, "sales_lines": []})
    assert (invoice["is_opening"], invoice["entry"]) == (True, None)
    listed = api.get("/invoices", as_of="2026-01-01")
    assert (listed["total_balance"], listed["ledger_balance"]) == (110000, 110000)
    # 前の年分の収入なので、源泉徴収税額には入れない
    assert api.get("/fiscal-years/2026/withholdings")["items"] == []

    loss = {"bad_debt_amount": 110000, "settled_on": "2026-06-30"}
    problem = _settle(api, invoice, 422, **loss)
    assert problem["code"] == "bad_debt_tax_category_required"
    for wrong in ("purchase_taxable_standard", "sale_taxable_standard"):
        problem = _settle(api, invoice, 422, **loss, bad_debt_tax_category_code=wrong)
        assert problem["code"] == "invalid_bad_debt_tax_category"
    result = _settle(api, invoice, **loss, bad_debt_tax_category_code="purchase_out_of_scope")
    assert result["invoices"][0]["balance_amount"] == 0


def test_bad_debt_is_split_by_tax_rate(api: Api, partner: str) -> None:
    lines = [
        {"amount": 30000, "tax_category_code": "sale_taxable_standard"},
        {"amount": 10001, "tax_category_code": "sale_taxable_reduced_food"},
        {"amount": 9999, "tax_category_code": "sale_exempt"},
    ]
    invoice = api.post(
        "/invoices",
        _invoice(partner, amount=50000, withholding_amount=0, sales_lines=lines),
    )
    result = _settle(api, invoice, bad_debt_amount=25000, settled_on="2026-12-31")
    assert [
        (x["tax_category_code"], x["amount"], x["tax_date"])
        for x in result["entry"]["lines"]
        if x["account_code"] == "bad_debts"
    ] == [
        ("bad_debt_taxable_standard", 15000, "2026-03-31"),
        ("bad_debt_taxable_reduced_food", 5000, "2026-03-31"),
        ("purchase_out_of_scope", 5000, "2026-12-31"),
    ]
    assert result["invoices"][0]["balance_amount"] == 25000


def test_accounts_that_break_the_ledger_are_rejected(api: Api, partner: str, invoice: Any) -> None:
    for code in ("accounts_receivable", "cash", "supplies"):
        lines = [{"account_code": code, "amount": 110000}]
        body = _invoice(partner, invoice_no="x", sales_lines=lines)
        problem = api.post("/invoices", body, 422)
        assert problem["errors"][0]["pointer"] == "/sales_lines/0/account_code"
    problem = _settle(
        api,
        invoice,
        422,
        cash_amount=1000,
        cash_account_code="cash",
        extra_lines=[{"account_code": "accounts_receivable", "amount": 500}],
    )
    assert problem["code"] == "invalid_extra_line"


def test_fee_is_a_purchase_from_the_payer(api: Api, partner: str, invoice: Any) -> None:
    def fee(**extra: Any) -> Any:
        result = _settle(api, invoice, fee_amount=100, cash_account_code="cash", **extra)
        return result["entry"]["lines"][0]

    line = fee()
    assert (line["account_code"], line["partner_id"]) == ("fees", partner)
    assert line["invoice_status"] == "TRANSITIONAL"
    registration = {"registration_no": "T1234567890123", "valid_from": "2023-10-01"}
    api.patch(f"/partners/{partner}", {"invoice_registrations": [registration]})
    # 登録番号があるだけでは、控除できるとはみなさない
    assert fee()["invoice_status"] == "NONE"
    assert fee(fee_invoice_status="QUALIFIED")["invoice_status"] == "QUALIFIED"


def test_fee_can_be_a_discount(api: Api, invoice: Any) -> None:
    result = _settle(
        api,
        invoice,
        cash_amount=109340,
        fee_amount=660,
        cash_account_code="cash",
        fee_is_discount=True,
    )
    fee = next(x for x in result["entry"]["lines"] if x["amount"] == 660)
    assert (fee["account_code"], fee["tax_date"], fee["tax_amount"]) == ("sales", "2026-03-31", 60)


def test_withholdings(api: Api, partner: str, invoice: Any) -> None:
    def total() -> tuple[int, int, int]:
        item = api.get("/fiscal-years/2026/withholdings")["items"][0]
        return item["revenue_amount"], item["withheld_amount"], item["unreceived_amount"]

    assert total() == (110000, 10210, 10210)
    # 一部だけ入金した
    _settle(api, invoice, cash_amount=40000, withholding_amount=4084, cash_account_code="cash")
    assert total() == (110000, 10210, 6126)
    # 見込みの残りは、残高を超えない
    extra = _settle(api, invoice, cash_amount=62000, cash_account_code="cash")
    assert total() == (110000, 8000, 3916)
    api.post(f"/settlements/{extra['settlement']['id']}/void", {"reason": "x"})
    # 翌年の入金でも、発生した年分の額になる。実際の額が見込みと違えば示す
    api.post("/fiscal-years", {"year": 2027})
    last = _settle(
        api,
        invoice,
        cash_amount=59816,
        withholding_amount=6100,
        cash_account_code="cash",
        settled_on="2027-01-20",
    )
    assert last["invoices"][0]["has_withholding_difference"]
    assert total() == (110000, 10184, 0)
    assert api.get("/fiscal-years/2027/withholdings")["items"] == []

    # 請求を使わずに計上した分
    direct = {
        "entry_date": "2026-05-29",
        "lines": [
            {"side": "DEBIT", "account_code": "cash", "amount": 89790},
            {"side": "DEBIT", "account_code": "owner_draw_withholding", "amount": 10210},
            {"side": "CREDIT", "account_code": "sales", "amount": 100000},
        ],
    }
    problem = api.post("/journal-entries", direct, 422)
    assert problem["errors"][0]["pointer"] == "/lines/1/partner_id"
    direct["lines"][1]["partner_id"] = partner  # type: ignore[index]
    entry = api.post("/journal-entries", direct)
    assert total() == (210000, 20394, 0)
    api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "x"})
    assert total() == (110000, 10184, 0)


def test_allocation_starts_from_the_remaining_amounts(api: Api, invoice: Any) -> None:
    path = f"/invoices/{invoice['id']}/suggested-allocation"

    def suggested(received: int, as_of: str = "2026-04-30") -> tuple[int, int]:
        found = api.get(path, as_of=as_of, received_amount=received)
        return found["cash_amount"], found["withholding_amount"]

    assert suggested(200_000) == (99_790, 10_210)
    assert suggested(50_000) == (50_000, 10_210)
    assert suggested(0) == (0, 10_210)
    # 残高が源泉徴収の見込みより少なければ、残高までにする
    _settle(api, invoice, cash_amount=105_000, cash_account_code="cash")
    assert suggested(50_000) == (0, 5_000)
    api.get(path, 404, as_of="2026-03-30", received_amount=0)


def test_payer_with_an_open_invoice_is_not_posted_by_rule(
    api: Api, partner: str, source: Any, april: bytes
) -> None:
    api.post("/invoices", _invoice(partner, amount=500000))
    api.post(
        "/posting-rules",
        {
            "name": "入金",
            "counterparty_pattern": "カクウシヨウジ",
            "account_code": "sales",
            "auto_post": True,
        },
    )
    assert api.upload(april)["auto_posted_count"] == 0


def test_combinations_stay_within_a_partner(api: Api, partner: str, receipt: Any) -> None:
    other = api.post("/partners", {"name": "別の商店"})["id"]
    for no, (who, amount) in enumerate([(partner, 50000), (partner, 48790), (other, 48790)]):
        api.post(
            "/invoices",
            _invoice(who, invoice_no=str(no), amount=amount, withholding_amount=0),
        )
    found = api.get(f"/transactions/{receipt['id']}/settlement-suggestions")["candidates"]
    assert [[a["cash_amount"] for a in c["allocations"]] for c in found] == [[50000, 48790]]


def test_receivable_ledger(api: Api, partner: str, invoice: Any, receipt: Any) -> None:
    result = _settle(api, invoice, transaction_id=receipt["id"], **FULL)
    api.post(f"/settlements/{result['settlement']['id']}/void", {"reason": "x"})
    api.entry("accounts_receivable", "sales", 700, "2026-06-01")
    response = api.client.get(
        "/api/books/v1/fiscal-years/2026/ledgers/receivable-ledger?format=csv"
    )
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [(r["取引先"], r["請求の番号"], r["種類"], r["残高"]) for r in rows] == [
        ("架空商事", "", "期首残高", "0"),
        ("架空商事", "A-003", "請求", "110000"),
        ("架空商事", "A-003", "消込", "0"),
        ("架空商事", "A-003", "反対仕訳", "110000"),
        ("取引先なし", "", "期首残高", "0"),
        ("取引先なし", "", "", "700"),
    ]
    listed = api.get("/invoices", as_of="2026-12-31")
    assert (listed["total_balance"], listed["ledger_balance"]) == (110000, 110700)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE invoice SET total_amount = 1",
        "UPDATE invoice SET accrual_date = '2026-01-01'",
        "UPDATE invoice SET voided_at = 'x', void_reason = 'x'",
        "DELETE FROM invoice",
        "INSERT OR REPLACE INTO invoice SELECT * FROM invoice",
        "UPDATE settlement SET settled_on = '2026-01-01'",
        "DELETE FROM settlement",
        "UPDATE settlement_allocation SET cash_amount = 1",
        "DELETE FROM settlement_allocation",
        "INSERT OR REPLACE INTO settlement_allocation SELECT * FROM settlement_allocation",
    ],
)
def test_database_rejects_direct_changes(api: Api, invoice: Any, sql: str) -> None:
    _settle(api, invoice, cash_amount=1000, cash_account_code="cash")
    with pytest.raises(IntegrityError), api.services.database.write() as c:
        c.execute(text(sql))


def test_database_rejects_over_allocation(api: Api, invoice: Any) -> None:
    result = _settle(api, invoice, cash_amount=1000, cash_account_code="cash")
    second = _settle(api, invoice, cash_amount=1000, cash_account_code="cash")
    api.post(f"/settlements/{second['settlement']['id']}/void", {"reason": "x"})
    other = api.post("/invoices", _invoice(invoice["partner_id"], invoice_no="x", amount=20000))
    insert = "INSERT INTO settlement_allocation VALUES (:s, :i, :n, 0, 0, 0)"
    values = {"s": result["settlement"]["id"], "i": other["id"]}
    with pytest.raises(IntegrityError), api.services.database.write() as c:
        c.execute(text(insert), {**values, "n": 20001})
    with api.services.database.rehearse() as c:
        c.execute(text(insert), {**values, "n": 20000})
        # 仕訳と合わない割り当ては、データの検査で見つける
        assert integrity.check(c)["settlement_entry_mismatch"] == 1


# 未決済の負債


def _accrual(api: Api, amount: int = 5500, day: str = "2026-03-31", **extra: Any) -> Any:
    return api.entry("communication", "accrued_liabilities", amount, day, **extra)


def _payment(bill: Any, amount: int, day: str = "2026-04-10") -> dict[str, Any]:
    return {
        "entry_date": day,
        "lines": [
            {
                "side": "DEBIT",
                "account_code": "accrued_liabilities",
                "amount": amount,
                "settles_line_id": bill["lines"][1]["id"],
            },
            {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": amount},
        ],
    }


def test_payment_of_an_accrued_expense(api: Api, source: Any, april: bytes) -> None:
    bill = _accrual(api, description="3 月分 通信料")
    api.upload(april)
    paid = next(t for t in api.get("/transactions")["items"] if t["amount"] == 5500)
    path = f"/transactions/{paid['id']}"
    found = api.get(f"{path}/suggestions")
    assert found["payable_entry_ids"] == [bill["id"]]
    first = found["suggestions"][0]
    assert (first["reason"], first["accrual_entry_id"]) == ("PAYMENT", bill["id"])
    assert first["lines"][0]["settles_line_id"] == bill["lines"][1]["id"]

    # 経費にすると 2 回計上になるので、確認が要る
    expense = {
        "entry_date": "2026-04-10",
        "lines": [
            {"side": "DEBIT", "account_code": "communication", "amount": 5500},
            {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 5500},
        ],
    }
    problem = api.post(f"{path}/posting", {"entry": expense}, 409)
    assert (problem["code"], problem["entry_ids"]) == ("possible_payment", [bill["id"]])

    entry = api.post(f"{path}/posting", {"entry": _payment(bill, 5500)})["entry"]
    assert api.get("/open-liabilities")["items"] == []
    # 支払いを取り消すまで、計上した仕訳は取り消せない
    problem = api.post(f"/journal-entries/{bill['id']}/reverse", {"reason": "x"}, 409)
    assert (problem["code"], problem["entry_ids"]) == ("has_settlements", [entry["id"]])
    api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "x"})
    assert api.get("/open-liabilities")["items"][0]["remaining_amount"] == 5500
    api.post(f"{path}/posting", {"entry": expense, "acknowledged_entry_ids": [bill["id"]]})


def test_liability_is_paid_in_parts(api: Api) -> None:
    bill = _accrual(api)
    first = api.post("/journal-entries", _payment(bill, 2000))
    assert api.get("/open-liabilities")["items"][0]["remaining_amount"] == 3500
    problem = api.post("/journal-entries", _payment(bill, 3501), 422)
    assert problem["errors"][0]["pointer"] == "/lines/0/amount"
    # 訂正では、打ち消した分を残りに戻してから確かめる
    path = f"/journal-entries/{first['id']}/correct"
    api.post(path, {"reason": "金額", "entry": _payment(bill, 5500)})
    assert api.get("/open-liabilities")["items"] == []
    assert api.services.inspect() == {}


def test_payment_must_point_to_an_open_liability(api: Api) -> None:
    bill = _accrual(api)
    wrong_account = _payment(bill, 100)
    wrong_account["lines"][0]["account_code"] = "accounts_payable"
    wrong_line = _payment(bill, 100)
    wrong_line["lines"][0]["settles_line_id"] = bill["lines"][0]["id"]
    for body in (wrong_account, wrong_line, _payment(bill, 100, "2026-03-30")):
        assert api.post("/journal-entries", body, 422)["code"] == "invalid_settlement_line"


def test_card_is_not_an_open_liability(api: Api, april: bytes) -> None:
    detected = api.upload(april, 422)["detected"]
    api.post(
        "/import-sources",
        {
            "name": "カード",
            "nature": "LEDGER",
            "ledger_account_code": "accrued_liabilities",
            "external_account_hash": detected["external_account_hash"],
        },
    )
    _accrual(api)
    assert api.get("/open-liabilities")["items"] == []


# どの操作の順でも成り立つ性質

operations = st.lists(
    st.tuples(
        st.sampled_from(["invoice", "settle", "void_settlement", "void_invoice"]),
        st.integers(0, 9),
        st.integers(1, 9),
        st.integers(0, 3),
    ),
    max_size=15,
)


@SHARED
@given(steps=operations)
def test_balances_agree_after_any_operations(api: Api, steps: list[Any]) -> None:
    """請求の残高の合計が、いつも帳簿の売掛金と一致する。"""
    from datetime import date

    from books.usecase import partners as masters
    from service_platform.problems import Problem

    with api.services.database.rehearse() as connection:
        ctx = Context(connection, "ui")
        partner = masters.create_partner(ctx, PartnerInput(name="取引先")).id
        invoices: list[str] = []
        settled: list[str] = []
        for action, target, amount, kind in steps:
            try:
                if action == "invoice":
                    total = amount * 1000
                    made = receivables.create_invoice(
                        ctx,
                        InvoiceInput(
                            partner_id=partner,
                            accrual_date=date(2026, 1 + kind, 1),
                            total_amount=total,
                            withholding_amount=total // 10,
                            sales_lines=[SalesLine(amount=total)],
                        ),
                    )
                    invoices.append(made.id)
                elif action == "settle" and invoices:
                    names = ("cash_amount", "withholding_amount", "fee_amount", "bad_debt_amount")
                    allocation: dict[str, Any] = {names[kind]: amount * 700}
                    result = settlements.settle(
                        ctx,
                        SettlementInput(
                            settled_on=date(2026, 6, 1),
                            cash_account_code="cash",
                            allocations=[
                                AllocationInput(
                                    invoice_id=invoices[target % len(invoices)], **allocation
                                )
                            ],
                        ),
                    )
                    settled.append(result.settlement.id)
                elif action == "void_settlement" and settled:
                    settlements.void(ctx, settled[target % len(settled)], VoidInput(reason="x"))
                elif action == "void_invoice" and invoices:
                    receivables.void_invoice(
                        ctx, invoices[target % len(invoices)], VoidInput(reason="x")
                    )
            except Problem:
                # 残高を超えるなど、決まりに合わない操作は、何も変えずに断る
                continue
        listed = receivables.list_invoices(ctx, date(2026, 12, 31))
        assert listed.total_balance == listed.ledger_balance
        assert all(x.balance_amount >= 0 for x in listed.items)
        assert integrity.check(connection) == {}
