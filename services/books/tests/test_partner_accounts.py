"""取引先の既定の科目を、仕訳の候補と、まとめた仕訳の初めの値に使う。"""

from typing import Any

import pytest
from conftest import Api
from test_bulk_posting import SHOP, account, group, shop  # noqa: F401
from test_card_statements import bank, card
from test_transactions import _entry


def add(api: Api, code: str | None = "books", name: str = "架空文具", **extra: Any) -> Any:
    body = {"name": name, "aliases": [SHOP], "default_account_code": code, **extra}
    return api.post("/partners", body)


def suggestions(api: Api, transaction: Any) -> list[Any]:
    return list(api.get(f"/transactions/{transaction['id']}/suggestions")["suggestions"])


# 出金の収益と、明細の口座と同じ科目
UNSUITABLE = ("sales", "ordinary_deposit")


def bulk(api: Api) -> Any:
    return group(api, api.get("/transaction-groups")["items"][0])


def template(api: Api) -> Any:
    return bulk(api)["template"]


def chosen_partner(api: Api) -> Any:
    return bulk(api)["partner_id"]


def test_default_account_is_suggested(api: Api, shop: list[Any]) -> None:  # noqa: F811
    assert suggestions(api, shop[0]) == []
    partner = add(api)
    [found] = suggestions(api, shop[0])
    assert (found["reason"], found["title"]) == ("PARTNER", "新聞図書費")
    assert found["reason_detail"] == "取引先「架空文具」の既定の科目"
    assert (found["partner_id"], found["lines"][0]["partner_id"]) == (partner["id"],) * 2
    first = template(api)
    assert (first["account_code"], first["partner_id"]) == ("books", partner["id"])
    assert first["reason_detail"] == found["reason_detail"]


def test_order_is_rule_document_partner_history(
    api: Api,
    shop: list[Any],  # noqa: F811
) -> None:
    entry = _entry("supplies", shop[0]["amount"], shop[0]["line_date"])
    api.post(f"/transactions/{shop[0]['id']}/posting", {"entry": entry})
    assert template(api)["account_code"] == "supplies"
    partner = add(api)
    api.document(b"%PDF-1", transaction_date="2026-04-10", amount=2201, partner_id=partner["id"])
    assert template(api)["account_code"] == "books"
    rule = {"name": "文具", "counterparty_pattern": SHOP, "account_code": "meetings"}
    api.post("/posting-rules", rule)
    reasons = [x["reason"] for x in suggestions(api, shop[1])]
    assert reasons == ["RULE", "DOCUMENT", "PARTNER", "HISTORY"]
    assert template(api)["account_code"] == "meetings"


def test_two_matching_partners_are_not_suggested(
    api: Api,
    shop: list[Any],  # noqa: F811
) -> None:
    partner = add(api)
    other = add(api, "supplies", name="カクウ　ブング", aliases=[])
    assert suggestions(api, shop[0]) == []
    assert template(api) is None
    assert chosen_partner(api) is None
    # 使わない取引先は、合う数に入れない
    api.patch(f"/partners/{other['id']}", {"is_active": False})
    assert suggestions(api, shop[0])[0]["title"] == "新聞図書費"
    assert chosen_partner(api) == partner["id"]
    # 使わない取引先だけに合うときは、まとめて仕訳の初めの値にもしない
    api.patch(f"/partners/{partner['id']}", {"is_active": False})
    assert chosen_partner(api) is None


@pytest.mark.parametrize("change", ["sales", "ordinary_deposit", "partner", "account"])
def test_document_keeps_the_partner_without_unsuitable_accounts(
    api: Api,
    shop: list[Any],  # noqa: F811
    change: str,
) -> None:
    """証憑の候補でも、使えない既定の科目は入れない。取引先と証憑は残す。"""
    partner = add(api, change if change in UNSUITABLE else "books", aliases=[])
    document = api.document(
        b"%PDF-1", transaction_date="2026-04-10", amount=2201, partner_id=partner["id"]
    )
    if change not in UNSUITABLE:
        [found] = suggestions(api, shop[1])
        assert (found["title"], found["lines"][0]["account_code"]) == ("新聞図書費", "books")
        path = "/accounts/books" if change == "account" else f"/partners/{partner['id']}"
        api.patch(path, {"is_active": False})
    [found] = suggestions(api, shop[1])
    assert (found["reason"], found["title"], found["lines"]) == ("DOCUMENT", "架空文具", [])
    assert (found["partner_id"], found["document_ids"]) == (partner["id"], [document["id"]])


@pytest.mark.parametrize("code", [None, "sales", "ordinary_deposit"])
def test_unsuitable_accounts_are_not_suggested(
    api: Api,
    shop: list[Any],  # noqa: F811
    code: str | None,
) -> None:
    """決めていないもの、出金の収益、明細の口座と同じ科目。"""
    add(api, code)
    assert suggestions(api, shop[0]) == []
    assert template(api) is None


def test_unused_partners_and_accounts_are_not_suggested(
    api: Api,
    shop: list[Any],  # noqa: F811
) -> None:
    partner = add(api)
    api.patch("/accounts/books", {"is_active": False})
    assert suggestions(api, shop[0]) == []
    api.patch("/accounts/books", {"is_active": True})
    api.patch(f"/partners/{partner['id']}", {"is_active": False})
    assert suggestions(api, shop[0]) == []


def test_receipts_and_refunds(api: Api, account: str) -> None:  # noqa: F811
    """入金には、経費の科目を出さない。カードの返金には、何も出さない。"""
    content = bank(("20260401", "カクウシヨウジ", 1000), ("20260402", card(SHOP, "100001"), 500))
    api.upload(content, source_id=account)
    receipt, refund = api.get("/transactions")["items"]
    partner = add(api, "books", aliases=["カクウシヨウジ", SHOP])
    assert suggestions(api, receipt) == []
    api.patch(f"/partners/{partner['id']}", {"default_account_code": "other_income"})
    [found] = suggestions(api, receipt)
    assert (found["reason"], found["lines"][1]["account_code"]) == ("PARTNER", "other_income")
    assert refund["is_card_refund"]
    assert suggestions(api, refund) == []


def test_default_account_does_not_post_automatically(api: Api, account: str) -> None:  # noqa: F811
    add(api)
    result = api.upload(bank(("20260401", card(SHOP, "100001"), -1100)), source_id=account)
    assert result["auto_posted_count"] == 0
    assert api.get("/journal-entries")["total"] == 0
