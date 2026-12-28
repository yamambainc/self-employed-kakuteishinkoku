"""同じ相手の未仕訳の取引を、まとめて仕訳する。"""

from typing import Any

import pytest
from conftest import Api
from test_card_statements import bank, card

BULK = "/transactions/bulk-posting"
SHOP, OTHER = "カクウ　ブング", "KAKU *BOOKS"


@pytest.fixture
def account(api: Api) -> str:
    made = api.post(
        "/import-sources",
        {"name": "口座", "nature": "LEDGER", "ledger_account_code": "ordinary_deposit"},
    )
    return str(made["id"])


@pytest.fixture
def shop(api: Api, account: str) -> list[Any]:
    """同じ店の 3 件と、別の店、名前の無い取引。"""
    content = bank(
        ("20260401", card(SHOP, "100001"), -1100),
        ("20260410", card(SHOP, "100002"), -2201),
        ("20260412", card(OTHER, "100003"), -3300),
        ("20260415", "", -500),
        ("20260502", card(SHOP, "100004"), -5500),
    )
    api.upload(content, source_id=account)
    return members(api)


def members(api: Api, direction: str = "OUT", index: int = 0) -> list[Any]:
    groups = [g for g in api.get("/transaction-groups")["items"] if g["direction"] == direction]
    return list(group(api, groups[index])["items"])


def group(api: Api, found: Any) -> Any:
    params = {k: found[k] for k in ("by", "name", "direction") if k in found}
    return api.get("/transaction-groups/transactions", **params)


def body(items: list[Any], account: str = "supplies", **extra: Any) -> dict[str, Any]:
    return {"transaction_ids": [x["id"] for x in items], "account_code": account, **extra}


def lines(item: Any) -> list[tuple[str, int]]:
    return [(x["account_name"], x["amount"]) for x in item["lines"]]


def test_groups_are_made_by_name(api: Api, shop: list[Any]) -> None:
    found = api.get("/transaction-groups")
    assert found["unnamed_count"] == 1
    first, second = found["items"]
    assert (first["count"], first["total_amount"]) == (3, 8801)
    assert (first["first_date"], first["last_date"]) == ("2026-04-01", "2026-05-02")
    assert (second["title"], second["count"]) == (OTHER, 1)
    april = api.get("/transaction-groups", **{"from": "2026-04-01", "to": "2026-04-30"})
    assert april["items"][0]["count"] == 2


def test_every_transaction_gets_its_own_entry(api: Api, shop: list[Any]) -> None:
    planned = api.post(BULK, body(shop), params={"dry_run": True})
    assert [lines(x)[0] for x in planned["items"]] == [
        ("消耗品費", 1100),
        ("消耗品費", 2201),
        ("消耗品費", 5500),
    ]
    assert api.get("/journal-entries")["total"] == 0

    result = api.post(BULK, body(shop, invoice_status="QUALIFIED"))
    assert [x["entry_date"] for x in result["items"]] == ["2026-04-01", "2026-04-10", "2026-05-02"]
    entries = [api.get(f"/journal-entries/{x['entry']['id']}") for x in result["items"]]
    assert {e["description"] for e in entries} == {SHOP}
    assert {e["lines"][0]["invoice_status"] for e in entries} == {"QUALIFIED"}
    assert api.get("/transactions")["counts"] == {"unposted": 2, "posted": 3}

    # 1 件だけを取り消すと、その取引だけが未仕訳に戻る
    api.post(f"/journal-entries/{entries[1]['id']}/reverse", {"reason": "私用だった"})
    detail = group(api, {"name": "カクウブング", "direction": "OUT"})
    assert [x["id"] for x in detail["items"]] == [shop[1]["id"]]
    assert detail["template"]["account_code"] == "supplies"


def test_private_spending(api: Api, shop: list[Any]) -> None:
    result = api.post(BULK, body(shop, "owner_draw"))
    assert lines(result["items"][0]) == [("事業主貸", 1100), ("普通預金", 1100)]


def test_ratio_is_applied_to_each_transaction(api: Api, shop: list[Any]) -> None:
    ratio = {"business_num": 1, "business_den": 2}
    result = api.post(BULK, body(shop, **ratio), params={"dry_run": True})
    assert lines(result["items"][1]) == [
        ("消耗品費", 1100),
        ("事業主貸", 1101),
        ("普通預金", 2201),
    ]
    problem = api.post(BULK, body(shop, "owner_draw", **ratio), 422)
    assert problem["errors"][0]["pointer"] == "/business_num"

    rule = {"account_code": "supplies", "business_num": 8, "business_den": 10}
    rule |= {"basis_note": "使用の時間", "valid_from": "2026-01-01"}
    made = api.post("/apportionment-rules", {**rule, "timing": "ENTRY"})
    registered = api.post(BULK, body(shop), params={"dry_run": True})
    assert lines(registered["items"][0])[:2] == [("消耗品費", 880), ("事業主貸", 220)]
    full = body(shop, business_num=1, business_den=1)
    assert lines(api.post(BULK, full, params={"dry_run": True})["items"][0])[0][1] == 1100

    # 年末にも按分すると、家事の分を 2 回除く
    api.patch(f"/apportionment-rules/{made['id']}", {"timing": "YEAR_END"})
    assert api.post(BULK, body(shop, **ratio), 422)["code"] == "ratio_not_applicable"


def test_one_obstacle_stops_everything(api: Api, shop: list[Any]) -> None:
    api.entry("supplies", "ordinary_deposit", 2201, "2026-04-11")
    assert [x["obstacle"] and x["obstacle"]["code"] for x in members(api)] == [
        None,
        "EXISTING_ENTRY",
        None,
    ]
    problem = api.post(BULK, body(shop), 409)
    assert problem["code"] == "bulk_not_possible"
    assert [x["transaction_id"] for x in problem["transactions"]] == [shop[1]["id"]]
    assert api.get("/transactions")["counts"]["posted"] == 0
    api.post(BULK, body([shop[0], shop[2]]))


def test_payables_and_receipts_are_left_out(api: Api, account: str) -> None:
    api.entry("supplies", "accrued_liabilities", 1100, "2026-03-31")
    partner = api.post("/partners", {"name": "架空商事", "aliases": ["カクウシヨウジ"]})
    api.post(
        "/invoices",
        {
            "partner_id": partner["id"],
            "accrual_date": "2026-04-01",
            "total_amount": 110000,
            "sales_lines": [{"account_code": "sales", "amount": 110000}],
        },
    )
    api.upload(
        bank(
            ("20260401", card(SHOP, "100001"), -1100),
            ("20260402", card(SHOP, "100002"), -1200),
            ("20260403", card(SHOP, "100002", "取消"), 1200),
            ("20260410", "振込 カ)カクウシヨウジ", 5000),
        ),
        source_id=account,
    )
    codes = {
        x["amount"]: x["obstacle"] and x["obstacle"]["code"]
        for g in api.get("/transaction-groups")["items"]
        for x in group(api, g)["items"]
    }
    refund = [x for x in members(api, "IN", 0) + members(api, "IN", 1) if x["amount"] == 1200]
    assert codes[1100] == "PAYABLE"
    assert codes[5000] == "RECEIVABLE"
    assert refund[0]["obstacle"]["code"] == "REFUND"


def test_closed_year_is_left_out(api: Api, account: str) -> None:
    api.upload(bank(("20270105", card(SHOP, "100001"), -1100)), source_id=account)
    [item] = members(api)
    assert item["obstacle"]["code"] == "YEAR_NOT_OPEN"
    assert api.post(BULK, body([item]), 409)["code"] == "bulk_not_possible"


def test_only_one_shop_at_a_time(api: Api, shop: list[Any]) -> None:
    mixed = shop + members(api, index=1)
    assert api.post(BULK, body(mixed), 422)["code"] == "mixed_transactions"
    unnamed = next(x for x in api.get("/transactions")["items"] if x["amount"] == 500)
    assert api.post(BULK, body([unnamed]), 422)["code"] == "mixed_transactions"
    assert api.post(BULK, body([{"id": "none"}]), 422)["code"] == "unknown_transaction"
    assert api.post(BULK, body([shop[0], shop[0]]), 400)["code"] == "invalid_request"


@pytest.mark.parametrize(
    ("extra", "pointer"),
    [
        ({"account_code": "rent"}, "/tax_category_code"),
        ({"account_code": "nothing"}, "/account_code"),
        ({"account_code": "ordinary_deposit"}, "/account_code"),
        ({"partner_id": "none"}, "/partner_id"),
        ({"account_code": "owner_draw", "invoice_status": "QUALIFIED"}, "/invoice_status"),
    ],
)
def test_errors_point_to_the_shared_fields(
    api: Api, shop: list[Any], extra: dict[str, Any], pointer: str
) -> None:
    problem = api.post(BULK, {**body(shop), **extra}, 422)
    assert [e["pointer"] for e in problem["errors"]] == [pointer]
    assert api.get("/journal-entries")["total"] == 0


def test_rule_for_the_shop(api: Api, account: str, shop: list[Any]) -> None:
    problem = api.post(
        BULK, body(shop, rule={"auto_post": True}, business_num=1, business_den=2), 422
    )
    assert problem["errors"][0]["pointer"] == "/rule/auto_post"
    assert api.get("/transactions")["counts"]["posted"] == 0

    result = api.post(BULK, body(shop[:1], rule={"auto_post": True}))
    assert result["rule"]["counterparty_pattern"] == "カクウブング"
    # すでにある未仕訳は、自動では確定しない
    assert api.get("/transactions")["counts"]["posted"] == 1
    again = api.post(BULK, body(shop[1:], rule={"auto_post": True}), 409)
    assert again["code"] == "rule_overlap"
    api.post(BULK, body(shop[1:]))
    content = bank(("20260601", card(SHOP, "200001"), -700), opening=87399)
    assert api.upload(content, source_id=account)["auto_posted_count"] == 1


def test_same_rule_is_not_made_twice(api: Api, shop: list[Any]) -> None:
    first = api.post(BULK, body(shop[:1], rule={"auto_post": False}))["rule"]
    second = api.post(BULK, body(shop[1:2], rule={"auto_post": False}))["rule"]
    assert second == first
    other = api.post(BULK, body(shop[2:], "books", rule={"auto_post": False}))["rule"]
    assert other["id"] != first["id"]


def test_payment_to_an_invoiced_partner_is_left_out(api: Api, account: str) -> None:
    """請求の残る取引先への出金は、返金などのことがあるので、確認なしで経費にしない。"""
    partner = api.post("/partners", {"name": "架空商事", "aliases": ["カクウシヨウジ"]})
    api.post(
        "/invoices",
        {
            "partner_id": partner["id"],
            "accrual_date": "2026-04-01",
            "total_amount": 110000,
            "sales_lines": [{"account_code": "sales", "amount": 110000}],
        },
    )
    rule = {"name": "外注", "counterparty_pattern": "カクウシヨウジ", "account_code": "supplies"}
    api.post("/posting-rules", {**rule, "auto_post": True})
    content = bank(("20260410", "振込 カ)カクウシヨウジ", -5000))
    assert api.upload(content, source_id=account)["auto_posted_count"] == 0
    [item] = members(api)
    assert item["obstacle"]["code"] == "RECEIVABLE"
    assert "出金" in item["obstacle"]["message"]


def test_same_wording_is_grouped_when_there_is_no_name(api: Api, account: str) -> None:
    """銀行の手数料と利息には、相手の名前が無い。"""
    api.upload(
        bank(
            ("20260210", "振込手数料", -145),
            ("20260215", "利息", 12),
            ("20260310", "振込手数料", -145),
            ("20260410", "口座振替", -5000),
            ("20260510", "口座振替　別の支払い", -6000),
        ),
        source_id=account,
    )
    groups = {g["title"]: g for g in api.get("/transaction-groups")["items"]}
    assert {k: (g["by"], g["count"]) for k, g in groups.items()} == {
        "振込手数料": ("DESCRIPTION", 2),
        "利息": ("DESCRIPTION", 1),
        "口座振替": ("DESCRIPTION", 1),
        "口座振替　別の支払い": ("DESCRIPTION", 1),
    }
    fees = group(api, groups["振込手数料"])
    assert fees["template"]["account_code"] == "fees"
    assert group(api, groups["利息"])["template"]["account_code"] == "owner_contribution"
    assert group(api, groups["口座振替"])["template"] is None
    api.post(BULK, body(fees["items"], "fees"))
    api.post(BULK, body(group(api, groups["口座振替"])["items"], "utilities"))
    # 摘要が全く同じものだけが、過去の仕訳の候補になる
    assert group(api, groups["口座振替　別の支払い"])["template"] is None
    api.upload(bank(("20260610", "口座振替", -5100), opening=88_722), source_id=account)
    [again] = [x for x in api.get("/transactions")["items"] if x["amount"] == 5100]
    [found] = api.get(f"/transactions/{again['id']}/suggestions")["suggestions"]
    assert (found["reason"], found["title"]) == ("HISTORY", "水道光熱費")


# 固定資産かもしれない買い物


@pytest.fixture
def purchase(api: Api, account: str) -> list[Any]:
    content = bank(
        ("20260401", card(SHOP, "100001"), -99_999), ("20260402", card(SHOP, "100002"), -100_000),
        opening=1_000_000,
    )  # fmt: skip
    api.upload(content, source_id=account)
    return members(api)


def _codes(api: Api) -> dict[str, str]:
    return {x["code"]: x["status"] for x in api.get("/fiscal-years/2026/closing-check")["items"]}


def test_large_purchase_must_be_checked(api: Api, purchase: list[Any]) -> None:
    problem = api.post(BULK, body(purchase), 409, params={"dry_run": True})
    assert problem["code"] == "possible_fixed_asset"
    assert [x["transaction_id"] for x in problem["transactions"]] == [purchase[1]["id"]]
    assert problem["items"][0]["limit_amount"] == 100_000
    # 資産の購入がありえない科目では、確かめない
    api.post(BULK, body(purchase, "outsourcing"), params={"dry_run": True})
    # 事業で使う割合が小さくても、全体の額で比べる
    half = body(purchase, business_num=1, business_den=2)
    assert api.post(BULK, half, 409)["items"][0]["amount"] == 100_000

    api.post(BULK, body(purchase, asset_review={"reason": "複数の品の合計"}))
    assert _codes(api)["possible_fixed_assets"] == "OK"


def test_large_purchase_in_one_transaction(api: Api, purchase: list[Any]) -> None:
    lines = [
        {"side": "DEBIT", "account_code": "repairs", "amount": 100_000},
        {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 100_000},
    ]
    content = {"entry": {"entry_date": "2026-04-02", "lines": lines}}
    path = f"/transactions/{purchase[1]['id']}/posting"
    assert api.post(path, content, 409)["code"] == "possible_fixed_asset"
    made = api.post(path, {**content, "asset_review": {"reason": "修理"}})["entry"]
    # 訂正しても、科目と額が同じなら、確かめ直さなくてよい
    entry = {**content["entry"], "description": "修理の代金"}
    api.post(f"/journal-entries/{made['id']}/correct", {"reason": "摘要", "entry": entry})
    assert _codes(api)["possible_fixed_assets"] == "OK"


def test_unchecked_purchase_is_listed_before_closing(api: Api) -> None:
    entry = api.entry("supplies", "cash", 198_000, "2026-04-02")
    path = "/fiscal-years/2026/asset-candidates"
    assert [x["entry"]["id"] for x in api.get(path)["items"]] == [entry["id"]]
    assert _codes(api)["possible_fixed_assets"] == "NOTICE"
    review = f"/journal-entries/{entry['id']}/asset-review"
    assert api.post(review, {"reason": "3 台の合計"})["items"] == []
    assert api.post(review, {"reason": "x"}, 409)["code"] == "asset_review_not_needed"
    assert _codes(api)["possible_fixed_assets"] == "OK"


def test_expense_becomes_an_asset(api: Api) -> None:
    lines = [
        {"side": "DEBIT", "account_code": "supplies", "amount": 158_400},
        {"side": "DEBIT", "account_code": "owner_draw", "amount": 39_600},
        {"side": "DEBIT", "account_code": "fees", "amount": 440},
        {"side": "CREDIT", "account_code": "cash", "amount": 198_440},
    ]
    entry = {"entry_date": "2026-04-02", "lines": lines}
    body = {"entry": entry, "account_codes": ["supplies"]}
    result = api.post("/fixed-assets/entry", body)
    assert [(x["account_code"], x["tax_category_code"]) for x in result["lines"]] == [
        ("tools", None),
        ("tools", "purchase_out_of_scope"),
        ("fees", None),
        ("cash", None),
    ]
    assert result["business_share"] == 8_000
    assert api.get("/journal-entries")["total"] == 0

    whole = {**entry, "lines": [lines[0], {**lines[3], "amount": 158_400}]}
    assert api.post("/fixed-assets/entry", {**body, "entry": whole})["business_share"] is None


def test_amount_follows_the_accounting_method(api: Api) -> None:
    """税抜経理では、仮払消費税を除いた額で比べる。"""
    settings = {"return_type": "BLUE", "consumption_tax_method": "STANDARD"}
    settings |= {"taxable_from": "2026-01-01", "tax_accounting": "EXCLUDED"}
    api.put("/fiscal-years/2026/settings", settings)
    lines = {"account_code": "supplies", "invoice_status": "QUALIFIED", "side": "DEBIT"}
    for amount in (109_998, 110_000):
        api.post(
            "/journal-entries",
            {
                "entry_date": "2026-04-02",
                "lines": [
                    {**lines, "amount": amount},
                    {"side": "CREDIT", "account_code": "cash", "amount": amount},
                ],
            },
        )
    items = api.get("/fiscal-years/2026/asset-candidates")["items"]
    assert [x["amount"] for x in items] == [100_000]


def test_rule_does_not_post_a_large_purchase(api: Api, account: str) -> None:
    rule = {"name": "店", "counterparty_pattern": "カクウブング", "account_code": "supplies"}
    api.post("/posting-rules", {**rule, "auto_post": True})
    content = bank(
        ("20260401", card(SHOP, "100001"), -99_999), ("20260402", card(SHOP, "100002"), -100_000),
        opening=1_000_000,
    )  # fmt: skip
    assert api.upload(content, source_id=account)["auto_posted_count"] == 1


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        (299_370, (330_000, 30_630)),  # 税抜 300,000 円から 10.21%
        (296_307, (330_000, 33_693)),  # 税込 330,000 円から 10.21%
        (269_370, (300_000, 30_630)),  # 消費税を請求しない報酬
        (1_893_700, (2_200_000, 306_300)),  # 100 万円を超える分は 20.42%
        (330_000, None),
        (123_457, None),
    ],
)
def test_amount_after_withholding(
    api: Api, account: str, received: int, expected: tuple[int, int] | None
) -> None:
    api.upload(bank(("20260410", "振込 カ)カクウシヨウジ", received)), source_id=account)
    [item] = members(api, "IN")
    found = item["withholding"]
    assert (found and (found["total_amount"], found["withholding_amount"])) == expected


def test_each_transaction_uses_the_credit_ratio_of_its_day(api: Api, account: str) -> None:
    """経過措置の割合が変わる日をまたいでも、1 件ずつ仕訳したときと同じ仕訳になる。"""
    settings = {
        "return_type": "BLUE",
        "consumption_tax_method": "STANDARD",
        "tax_accounting": "EXCLUDED",
        "taxable_from": "2026-01-01",
    }
    api.put("/fiscal-years/2026/settings", settings)
    days = ("20260929", "20260930", "20261001", "20261002")
    api.upload(bank(*((d, card(SHOP, d[2:]), -11_000) for d in days)), source_id=account)
    items = members(api)
    result = api.post(BULK, body(items, invoice_status="TRANSITIONAL"))["items"]
    amounts = [dict(lines(x)) for x in result]
    # 消費税 1,000 円の 80%。10 月からは 70%
    assert [x["仮払消費税"] for x in amounts] == [800, 800, 700, 700]
    for item, day, amount in zip(result, days, amounts, strict=True):
        single = api.post(
            "/journal-entries",
            {
                "entry_date": f"{day[:4]}-{day[4:6]}-{day[6:]}",
                "lines": [
                    {
                        "side": "DEBIT",
                        "account_code": "supplies",
                        "amount": 11_000,
                        "invoice_status": "TRANSITIONAL",
                    },
                    {"side": "CREDIT", "account_code": "cash", "amount": 11_000},
                ],
            },
        )
        assert lines(single)[:2] == lines(item)[:2], amount


def test_payable_made_by_a_rule_stops_a_later_payment(api: Api, account: str) -> None:
    """同じ取込で計上した未払金の支払いを、もう一度経費にしない。"""
    for name, pattern, code, direction in (
        ("借りた分", "カクウカシ", "accrued_liabilities", "IN"),
        ("店", "カクウブング", "supplies", "OUT"),
    ):
        rule = {"name": name, "counterparty_pattern": pattern, "account_code": code}
        api.post("/posting-rules", {**rule, "direction": direction, "auto_post": True})
    content = bank(
        ("20260401", card(SHOP, "100001"), -1100),
        ("20260402", "振込 カクウ　カシ", 1100),
        ("20260403", card(SHOP, "100002"), -1100),
        ("20260404", card(SHOP, "100003"), -2200),
    )
    assert api.upload(content, source_id=account)["auto_posted_count"] == 3
    [left] = members(api)
    assert (left["line_date"], left["obstacle"]["code"]) == ("2026-04-03", "PAYABLE")
