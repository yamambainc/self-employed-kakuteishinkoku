"""手数料と貸倒れを、請求の売上の行に割り振った仕訳。端数と税区分のすべてを確かめる。"""

from typing import Any

import pytest
from books.domain.settlement import SalePart, bad_debts, split
from conftest import Api
from hypothesis import given
from hypothesis import strategies as st

SALES = (
    (33_333, "sale_taxable_standard"),
    (10_001, "sale_taxable_reduced_food"),
    (7, "sale_exempt"),
    (20_000, "sale_taxable_standard"),
    (6_660, "sale_out_of_scope"),
)
CASES: dict[str, tuple[dict[str, Any], list[Any]]] = {
    "手数料を値引きにする": (
        {
            "cash_amount": 1000,
            "fee_amount": 1001,
            "fee_is_discount": True,
            "cash_account_code": "cash",
        },
        [
            ("DEBIT", "cash", 1000, None, None, None),
            ("DEBIT", "sales", 476, "sale_return_taxable_standard", "2026-03-31", None),
            ("DEBIT", "sales", 143, "sale_return_taxable_reduced_food", "2026-03-31", None),
            ("DEBIT", "sales", 285, "sale_return_taxable_standard", "2026-03-31", None),
            ("DEBIT", "sales", 97, "sale_out_of_scope", "2026-10-20", None),
            ("CREDIT", "accounts_receivable", 2001, None, None, None),
        ],
    ),
    "1 円の値引き": (
        {
            "cash_amount": 1000,
            "fee_amount": 1,
            "fee_is_discount": True,
            "cash_account_code": "cash",
        },
        [
            ("DEBIT", "cash", 1000, None, None, None),
            ("DEBIT", "sales", 1, "sale_out_of_scope", "2026-10-20", None),
            ("CREDIT", "accounts_receivable", 1001, None, None, None),
        ],
    ),
    "手数料を経費にする": (
        {"cash_amount": 1000, "fee_amount": 1001, "cash_account_code": "cash"},
        [
            ("DEBIT", "cash", 1000, None, None, None),
            ("DEBIT", "fees", 1001, "purchase_taxable_standard", "2026-10-20", "TRANSITIONAL"),
            ("CREDIT", "accounts_receivable", 2001, None, None, None),
        ],
    ),
    "請求先の適格請求書がある手数料": (
        {
            "cash_amount": 1000,
            "fee_amount": 1001,
            "fee_invoice_status": "QUALIFIED",
            "cash_account_code": "cash",
        },
        [
            ("DEBIT", "cash", 1000, None, None, None),
            ("DEBIT", "fees", 1001, "purchase_taxable_standard", "2026-10-20", "QUALIFIED"),
            ("CREDIT", "accounts_receivable", 2001, None, None, None),
        ],
    ),
    "一部の貸倒れ": (
        {"bad_debt_amount": 10003},
        [
            ("DEBIT", "bad_debts", 7620, "bad_debt_taxable_standard", "2026-03-31", None),
            ("DEBIT", "bad_debts", 1429, "bad_debt_taxable_reduced_food", "2026-03-31", None),
            ("DEBIT", "bad_debts", 954, "purchase_out_of_scope", "2026-10-20", None),
            ("CREDIT", "accounts_receivable", 10003, None, None, None),
        ],
    ),
    "全額の貸倒れ": (
        {"bad_debt_amount": 70001},
        [
            ("DEBIT", "bad_debts", 53333, "bad_debt_taxable_standard", "2026-03-31", None),
            ("DEBIT", "bad_debts", 10001, "bad_debt_taxable_reduced_food", "2026-03-31", None),
            ("DEBIT", "bad_debts", 6667, "purchase_out_of_scope", "2026-10-20", None),
            ("CREDIT", "accounts_receivable", 70001, None, None, None),
        ],
    ),
    "源泉徴収と値引きと貸倒れ": (
        {
            "cash_amount": 50000,
            "withholding_amount": 7147,
            "fee_amount": 770,
            "bad_debt_amount": 12084,
            "fee_is_discount": True,
            "cash_account_code": "cash",
        },
        [
            ("DEBIT", "cash", 50000, None, None, None),
            ("DEBIT", "owner_draw_withholding", 7147, None, None, None),
            ("DEBIT", "sales", 366, "sale_return_taxable_standard", "2026-03-31", None),
            ("DEBIT", "sales", 110, "sale_return_taxable_reduced_food", "2026-03-31", None),
            ("DEBIT", "sales", 219, "sale_return_taxable_standard", "2026-03-31", None),
            ("DEBIT", "sales", 75, "sale_out_of_scope", "2026-10-20", None),
            ("DEBIT", "bad_debts", 9206, "bad_debt_taxable_standard", "2026-03-31", None),
            ("DEBIT", "bad_debts", 1726, "bad_debt_taxable_reduced_food", "2026-03-31", None),
            ("DEBIT", "bad_debts", 1152, "purchase_out_of_scope", "2026-10-20", None),
            ("CREDIT", "accounts_receivable", 70001, None, None, None),
        ],
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_settlement_lines(api: Api, name: str) -> None:
    body, expected = CASES[name]
    assert _settle(api, body) == expected


def _settle(api: Api, body: dict[str, Any]) -> list[Any]:
    partner = api.post("/partners", {"name": "架空商事"})["id"]
    invoice = api.post(
        "/invoices",
        {
            "partner_id": partner,
            "invoice_no": "A-1",
            "accrual_date": "2026-03-31",
            "total_amount": sum(amount for amount, _ in SALES),
            "withholding_amount": 0,
            "sales_lines": [
                {"account_code": "sales", "amount": amount, "tax_category_code": code}
                for amount, code in SALES
            ],
        },
    )
    parts = {k: v for k, v in body.items() if k.endswith("_amount")}
    rest = {k: v for k, v in body.items() if k not in parts}
    result = api.post(
        "/settlements",
        {
            "settled_on": "2026-10-20",
            "allocations": [{"invoice_id": invoice["id"], **parts}],
            **rest,
        },
    )
    assert api.services.inspect() == {}
    lines = result["entry"]["lines"]
    assert {x["partner_id"] for x in lines[1:]} <= {partner}
    return [
        (
            x["side"],
            x["account_code"],
            x["amount"],
            x["tax_category_code"],
            x["tax_date"],
            x["invoice_status"],
        )
        for x in lines
    ]


@given(
    amounts=st.lists(st.integers(1, 10**9), min_size=1, max_size=8),
    amount=st.integers(1, 10**9),
)
def test_split_keeps_the_total(amounts: list[int], amount: int) -> None:
    codes = ("sale_taxable_standard", "sale_exempt")
    sales = [SalePart("sales", codes[i % 2], n) for i, n in enumerate(amounts)]
    parts = split(sales, amount)
    assert sum(x.amount for x in parts) == amount
    assert all(x.amount > 0 for x in parts)
    assert sum(bad_debts(sales, amount).values()) == amount
