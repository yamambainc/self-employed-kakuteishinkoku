"""固定資産の登録、償却の仕訳、除却と売却、家事按分。"""

import csv
import io
from typing import Any

import pytest
from conftest import SETTINGS, Api
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

FULL_YEAR = {"from": "2026-01-01", "to": "2026-12-31"}


def _asset(**extra: Any) -> dict[str, Any]:
    return {
        "name": "作業机",
        "account_code": "tools",
        "asset_class": "TOOLS",
        "acquired_on": "2026-06-20",
        "service_started_on": "2026-07-01",
        "acquisition_amount": 150000,
        "treatment": "STRAIGHT_LINE",
        "useful_life_years": 15,
        "useful_life_note": "事務机（主に金属製）",
        "usages": [{"business_num": 80, "business_den": 100, "valid_from": "2026-07-01"}],
        **extra,
    }


def _buy(api: Api, amount: int = 150000, day: str = "2026-06-20", account: str = "tools") -> Any:
    return api.entry(account, "cash", amount, day)


def _lines(entry: Any) -> list[tuple[str, str, int]]:
    return [(x["side"], x["account_code"], x["amount"]) for x in entry["lines"]]


def _balance(api: Api, account: str, year: int = 2026) -> int:
    period = {"from": f"{year}-01-01", "to": f"{year}-12-31"}
    return int(api.get("/reports/ledger", account=account, **period)["closing_amount"])


@pytest.fixture
def desk(api: Api) -> Any:
    entry = _buy(api)
    return api.post("/fixed-assets", _asset(acquisition_entry_id=entry["id"]))


def test_schedule_is_shown_before_registering(api: Api) -> None:
    schedule = api.post("/fixed-assets/schedule", _asset())
    # 設計の画面の見本と同じ額
    assert [
        (y["year"], y["depreciation_amount"], y["expense_amount"], y["closing_book_amount"])
        for y in schedule["years"][:3]
    ] == [(2026, 5025, 4020, 144975), (2027, 10050, 8040, 134925), (2028, 10050, 8040, 124875)]
    last = schedule["years"][-1]
    assert (last["year"], last["closing_book_amount"]) == (2041, 1)
    assert schedule["years"][0]["steps"][0]["rules"][0]["source_url"].startswith("https://")
    assert api.get("/fixed-assets")["items"] == []


def test_depreciation_entry(api: Api, desk: Any) -> None:
    path = "/fiscal-years/2026/adjustments/depreciation"
    assert api.get(path)["status"] == "MISSING"
    wrong = api.post(path, {"expected_input_hash": "0" * 64}, 409)
    assert wrong["code"] == "calculation_changed"

    done = api.adjust("depreciation")
    assert done["status"] == "CURRENT"
    entry = done["registered"][0]
    assert _lines(entry) == [
        ("DEBIT", "depreciation", 4020),
        ("DEBIT", "owner_draw", 1005),
        ("CREDIT", "tools", 5025),
    ]
    assert (entry["entry_date"], entry["kind"]) == ("2026-12-31", "ADJUSTMENT")
    problem = api.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "x"}, 409)
    assert problem["managed_by"] == "/fiscal-years/2026/adjustments/depreciation"
    assert _balance(api, "tools") == 144975
    report = api.get("/fiscal-years/2026/depreciation")
    assert report["accounts"] == [
        {
            "account_code": "tools",
            "account_name": "工具器具備品",
            "register_amount": 144975,
            "ledger_amount": 144975,
        }
    ]

    # 変わらなければ、仕訳を増やさない
    before = api.get("/journal-entries")["total"]
    api.adjust("depreciation")
    assert api.get("/journal-entries")["total"] == before

    # 割合を直すと、作り直しが要る
    change = {**_asset(acquisition_entry_id=desk["acquisition_entry_id"])}
    change["usages"][0]["business_num"] = 50
    api.put(f"/fixed-assets/{desk['id']}", change)
    assert api.get(path)["status"] == "STALE"
    again = api.adjust("depreciation")
    assert _lines(again["registered"][0])[0] == ("DEBIT", "depreciation", 2512)
    assert api.get("/journal-entries")["total"] == before + 2
    assert api.services.inspect() == {}


def test_next_year_continues_from_the_saved_result(api: Api, desk: Any) -> None:
    api.post("/fiscal-years", {"year": 2027})
    path = "/fiscal-years/2027/adjustments/depreciation"
    plan = api.get(path)
    assert plan["problems"][0]["target_id"] == desk["id"]
    problem = api.post(path, {"expected_input_hash": plan["input_hash"]}, 409)
    assert problem["code"] == "calculation_not_possible"
    api.adjust("depreciation")
    api.adjust("depreciation", 2027)
    history = api.get(f"/fixed-assets/{desk['id']}")["history"]
    assert [h["closing_book_amount"] for h in history] == [144975, 134925]
    assert _balance(api, "tools", 2027) == 134925


@pytest.mark.parametrize(
    ("change", "available"),
    [
        ({"acquisition_amount": 99999}, {"EXPENSE"}),
        (
            {"acquisition_amount": 150000},
            {"STRAIGHT_LINE", "DECLINING_BALANCE", "LUMP_SUM_3Y", "SMALL_ASSET_SPECIAL"},
        ),
        # 2026-04-01 から、特例は 40 万円未満になる
        (
            {"acquisition_amount": 399999},
            {"STRAIGHT_LINE", "DECLINING_BALANCE", "SMALL_ASSET_SPECIAL"},
        ),
        (
            {"acquisition_amount": 399999, "acquired_on": "2026-03-31"},
            {"STRAIGHT_LINE", "DECLINING_BALANCE"},
        ),
        (
            {"acquisition_amount": 99999, "is_rental": True},
            {"STRAIGHT_LINE", "DECLINING_BALANCE"},
        ),
        ({"asset_class": "BUILDING", "acquisition_amount": 900000}, {"STRAIGHT_LINE"}),
        ({"asset_class": "DEFERRED"}, {"DEFERRED_OPTIONAL", "DEFERRED_EQUAL"}),
    ],
)
def test_options(api: Api, change: dict[str, Any], available: set[str]) -> None:
    query = {
        "asset_class": "TOOLS",
        "acquired_on": "2026-06-20",
        "service_started_on": "2026-07-01",
        "acquisition_amount": 150000,
        **change,
    }
    found = api.get("/fixed-assets/options", **query)["items"]
    assert {x["treatment"] for x in found if x["is_available"]} == available
    assert all(x["note"] for x in found if not x["is_available"])


def test_special_is_only_for_blue_and_within_the_limit(api: Api) -> None:
    special = {"treatment": "SMALL_ASSET_SPECIAL", "useful_life_years": None}
    for i in range(7):
        api.post("/fixed-assets", _asset(name=f"PC {i}", acquisition_amount=390000, **special))
    over = _asset(acquisition_amount=390000, **special)
    problem = api.post("/fixed-assets", over, 422)
    assert problem["code"] == "special_limit_exceeded"
    api.post("/fixed-assets", _asset(acquisition_amount=270000, **special))
    report = api.get("/fiscal-years/2026/depreciation")
    assert (report["special_limit_amount"], report["special_used_amount"]) == (3000000, 3000000)

    # 廃業日を入れると、限度額が月割で減る
    api.patch("/fiscal-years/2026", {"closed_business_on": "2026-06-30"})
    assert api.get("/fiscal-years/2026/depreciation")["special_limit_amount"] == 1500000
    api.put("/fiscal-years/2026/settings", {**SETTINGS, "return_type": "WHITE"})
    problem = api.post("/fixed-assets", _asset(**special), 422)
    assert problem["code"] == "treatment_not_available"


def test_registration_is_checked(api: Api) -> None:
    entry = _buy(api)
    cases: list[tuple[dict[str, Any], str]] = [
        ({"account_code": "cash"}, "/account_code"),
        ({"account_code": "land"}, "/account_code"),
        ({"service_started_on": "2026-06-19"}, "/service_started_on"),
        ({"service_started_on": "2027-01-01"}, "/service_started_on"),
        ({"useful_life_years": None}, "/useful_life_years"),
        ({"treatment": "LUMP_SUM_3Y", "acquisition_amount": 200000}, "/treatment"),
        ({"acquired_on": "2020-01-01", "service_started_on": "2020-01-01"}, "/opening_year"),
        (
            {"acquisition_entry_id": entry["id"], "acquisition_amount": 150001},
            "/acquisition_entry_id",
        ),
    ]
    for change, pointer in cases:
        problem = api.post("/fixed-assets", _asset(**change), 422)
        assert problem["errors"][0]["pointer"] == (pointer), change
    # 1 つの仕訳の額を、2 つの資産に重ねて使えない
    api.post("/fixed-assets", _asset(acquisition_entry_id=entry["id"]))
    problem = api.post("/fixed-assets", _asset(acquisition_entry_id=entry["id"]), 422)
    assert problem["errors"][0]["pointer"] == "/acquisition_entry_id"


def test_unregistered_acquisition_is_listed(api: Api) -> None:
    entry = _buy(api)
    found = api.get("/fixed-assets/unregistered")["items"]
    assert [(x["entry"]["id"], x["amount"]) for x in found] == [(entry["id"], 150000)]
    asset = api.post("/fixed-assets", _asset(acquisition_entry_id=entry["id"]))
    assert api.get("/fixed-assets/unregistered")["items"] == []
    voided = api.post(f"/fixed-assets/{asset['id']}/void", {"reason": "誤り"})
    assert voided["voided_at"]
    assert len(api.get("/fixed-assets/unregistered")["items"]) == 1
    assert api.put(f"/fixed-assets/{asset['id']}", _asset(), 409)["code"] == "asset_voided"


def test_asset_brought_from_private_use(api: Api) -> None:
    """国税庁 No.2109 の計算例の形で、転用日までの減価を引く。"""
    asset = api.post(
        "/fixed-assets",
        _asset(
            name="自宅で使っていた PC",
            acquired_on="2024-01-10",
            service_started_on="2026-01-10",
            acquisition_amount=300000,
            useful_life_years=4,
            is_converted=True,
            usages=[],
        ),
    )
    # 300,000 × 0.9 × 6 年の旧定額法 0.166 × 2 年
    assert asset["private_use_reduction_amount"] == 89640
    entry = api.get(f"/journal-entries/{asset['acquisition_entry']['id']}")
    assert _lines(entry) == [("DEBIT", "tools", 210360), ("CREDIT", "owner_contribution", 210360)]
    assert entry["managed_by"] == {"kind": "ASSET", "id": asset["id"]}
    api.adjust("depreciation")
    item = api.get("/fiscal-years/2026/depreciation")["items"][0]["result"]
    assert (item["opening_book_amount"], item["depreciation_amount"]) == (210360, 75000)
    assert _balance(api, "tools") == 135360
    api.post(f"/fixed-assets/{asset['id']}/void", {"reason": "誤り"})
    assert _balance(api, "tools") == 0
    assert api.services.inspect() == {}


def test_changing_a_converted_asset_replaces_its_entry(api: Api) -> None:
    body = _asset(
        acquired_on="2024-01-10",
        service_started_on="2026-01-10",
        acquisition_amount=300000,
        useful_life_years=4,
        is_converted=True,
        usages=[],
    )
    asset = api.post("/fixed-assets", body)
    old = asset["acquisition_entry"]["id"]
    # 計算に使わない値だけなら、仕訳はそのまま
    named = api.put(f"/fixed-assets/{asset['id']}", {**body, "name": "PC"})
    assert named["acquisition_entry"]["id"] == old

    changed = api.put(f"/fixed-assets/{asset['id']}", {**body, "acquisition_amount": 200000})
    # 200,000 × 0.9 × 0.166 × 2 年
    assert changed["private_use_reduction_amount"] == 59760
    reversal = api.get(f"/journal-entries/{old}")["reversed_by"]["id"]
    entry = api.get(f"/journal-entries/{reversal}")
    assert entry["reason"] == "固定資産の変更"
    assert _lines(entry) == [("CREDIT", "tools", 210360), ("DEBIT", "owner_contribution", 210360)]
    new = api.get(f"/journal-entries/{changed['acquisition_entry']['id']}")
    assert _lines(new) == [("DEBIT", "tools", 140240), ("CREDIT", "owner_contribution", 140240)]
    assert _balance(api, "tools") == 140240
    assert api.services.inspect() == {}


def test_opening_asset(api: Api) -> None:
    api.put(
        "/fiscal-years/2026/opening-balances",
        {"lines": [{"account_code": "vehicles", "amount": 500000}]},
    )
    api.post(
        "/fixed-assets",
        _asset(
            name="車",
            account_code="vehicles",
            asset_class="VEHICLE",
            acquired_on="2023-01-05",
            service_started_on="2023-01-05",
            acquisition_amount=1200000,
            useful_life_years=6,
            opening_year=2026,
            opening_book_amount=500000,
            usages=[{"business_num": 1, "business_den": 2, "valid_from": "2023-01-05"}],
        ),
    )
    assert api.get("/fiscal-years/2026/depreciation")["accounts"][0]["ledger_amount"] == 500000
    entry = api.adjust("depreciation")["registered"][0]
    assert _lines(entry)[2] == ("CREDIT", "vehicles", 200400)
    assert _balance(api, "vehicles") == 299600


def test_sale_as_capital_gain(api: Api, desk: Any) -> None:
    """売却の額と帳簿価額を、別の組で記帳する。"""
    path = f"/fixed-assets/{desk['id']}/disposal"
    sold = api.post(
        path,
        {
            "kind": "SOLD",
            "disposed_on": "2026-10-15",
            "proceeds_amount": 100000,
            "expense_amount": 5000,
            "cash_account_code": "cash",
        },
    )
    entries = [api.get(f"/journal-entries/{e['id']}") for e in sold["disposal"]["entries"]]
    # 7 月から 10 月までの 4 か月。150,000 × 0.067 × 4 ÷ 12
    assert sold["history"][0]["depreciation_amount"] == 3350
    assert [_lines(e) for e in entries] == [
        [("DEBIT", "owner_draw", 146650), ("CREDIT", "tools", 146650)],
        [
            ("DEBIT", "cash", 100000),
            ("CREDIT", "owner_contribution", 80000),
            ("CREDIT", "owner_contribution", 20000),
        ],
        [("DEBIT", "owner_draw", 4000), ("DEBIT", "owner_draw", 1000), ("CREDIT", "cash", 5000)],
    ]
    taxes = [x["tax_category_code"] for x in entries[1]["lines"]]
    assert taxes == [None, "sale_taxable_standard", None]
    depreciation = api.get(f"/journal-entries/{sold['history'][0]['entry']['id']}")
    assert depreciation["entry_date"] == "2026-10-15"
    assert _balance(api, "tools") == 0
    # 計上した償却は、年末の償却の計算と同じになる
    assert api.get("/fiscal-years/2026/adjustments/depreciation")["status"] == "CURRENT"
    # 事業所得の収入にはならない
    statement = api.get("/reports/income-statement", **FULL_YEAR)
    assert (statement["revenue_amount"], statement["expense_amount"]) == (0, 2680)

    problem = api.post(f"/journal-entries/{entries[0]['id']}/reverse", {"reason": "x"}, 409)
    assert problem["managed_by"] == f"/fixed-assets/{desk['id']}/disposal/void"
    assert api.post(path, {"kind": "RETIRED", "disposed_on": "2026-12-01"}, 409)["code"] == (
        "already_disposed"
    )
    back = api.post(f"{path}/void", {"reason": "売却の取りやめ"})
    assert (back["disposal"], back["history"]) == (None, [])
    assert _balance(api, "tools") == 150000
    assert api.services.inspect() == {}


def test_retirement_replaces_the_saved_depreciation(api: Api, desk: Any) -> None:
    """1 年分の償却を計上した後に除却すると、除却までの分に作り直す。"""
    saved = api.adjust("depreciation")["registered"][0]
    body = {"kind": "RETIRED", "disposed_on": "2026-10-15"}
    retired = api.post(f"/fixed-assets/{desk['id']}/disposal", body)
    before = api.get(f"/journal-entries/{saved['id']}")
    reversal = api.get(f"/journal-entries/{before['reversed_by']['id']}")
    assert reversal["reason"] == "除却や売却による作り直し"
    assert reversal["entry_date"] == "2026-12-31"
    assert _lines(reversal) == [
        ("CREDIT", "depreciation", 4020),
        ("CREDIT", "owner_draw", 1005),
        ("DEBIT", "tools", 5025),
    ]
    [history] = retired["history"]
    assert history["depreciation_amount"] == 3350
    assert _lines(api.get(f"/journal-entries/{history['entry']['id']}"))[2] == (
        "CREDIT",
        "tools",
        3350,
    )
    assert _balance(api, "tools") == 0
    assert api.services.inspect() == {}


def test_retirement_loss_is_split(api: Api, desk: Any) -> None:
    path = f"/fixed-assets/{desk['id']}/disposal"
    body = {
        "kind": "RETIRED",
        "disposed_on": "2026-10-15",
        "proceeds_amount": 5000,
        "insurance_amount": 1650,
        "cash_account_code": "cash",
    }
    problem = api.post(path, {**body, "proceeds_amount": 145001}, 422)
    assert problem["code"] == "invalid_disposal"
    retired = api.post(path, body)
    entry = api.get(f"/journal-entries/{retired['disposal']['entries'][0]['id']}")
    assert _lines(entry) == [
        ("DEBIT", "cash", 6650),
        ("DEBIT", "asset_retirement_loss", 112000),
        ("DEBIT", "owner_draw", 28000),
        ("CREDIT", "tools", 4000),
        ("CREDIT", "tools", 142650),
    ]
    # 廃材を売った額の、事業の分だけが課税売上げになる
    taxes = [x["tax_category_code"] for x in entry["lines"] if x["side"] == "CREDIT"]
    assert taxes == ["sale_taxable_standard", None]


def test_disposal_input_is_checked(api: Api, desk: Any) -> None:
    path = f"/fixed-assets/{desk['id']}/disposal"
    sold = {
        "kind": "SOLD",
        "disposed_on": "2026-10-15",
        "proceeds_amount": 1000,
        "cash_account_code": "cash",
    }
    for change, field in (
        ({"tax_category_code": "purchase_taxable_standard"}, "/tax_category_code"),
        ({"cash_account_code": "supplies"}, "/cash_account_code"),
        ({"cash_account_code": "sales"}, "/cash_account_code"),
        ({"cash_account_code": "tools"}, "/cash_account_code"),
    ):
        problem = api.post(path, {**sold, **change}, 422)
        assert problem["errors"][0]["pointer"] == field


def test_private_use_is_a_deemed_sale(api: Api, desk: Any) -> None:
    api.put(
        "/fiscal-years/2026/settings",
        {**SETTINGS, "consumption_tax_method": "STANDARD", "taxable_from": "2026-01-01"},
    )
    path = f"/fixed-assets/{desk['id']}/disposal"
    body = {"kind": "PRIVATE_USE", "disposed_on": "2026-10-15"}
    assert api.post(path, body, 422)["errors"][0]["pointer"] == "/proceeds_amount"
    moved = api.post(path, {**body, "proceeds_amount": 60000})
    entries = [api.get(f"/journal-entries/{e['id']}") for e in moved["disposal"]["entries"]]
    assert [_lines(e) for e in entries] == [
        [("DEBIT", "owner_draw", 146650), ("CREDIT", "tools", 146650)],
        [("DEBIT", "owner_draw", 48000), ("CREDIT", "owner_contribution", 48000)],
    ]
    assert entries[1]["lines"][1]["tax_category_code"] == "sale_taxable_standard"


def test_lump_sum_continues_after_the_sale(api: Api) -> None:
    entry = _buy(api, 180000)
    asset = api.post(
        "/fixed-assets",
        _asset(
            acquisition_amount=180000,
            treatment="LUMP_SUM_3Y",
            useful_life_years=None,
            usages=[],
            acquisition_entry_id=entry["id"],
        ),
    )
    sold = api.post(
        f"/fixed-assets/{asset['id']}/disposal",
        {
            "kind": "SOLD",
            "disposed_on": "2026-12-01",
            "proceeds_amount": 50000,
            "cash_account_code": "cash",
        },
    )
    # 帳簿価額は除かず、売却の額は事業の収入になる
    assert len(sold["disposal"]["entries"]) == 1
    entry = api.get(f"/journal-entries/{sold['disposal']['entries'][0]['id']}")
    assert _lines(entry) == [("DEBIT", "cash", 50000), ("CREDIT", "other_income", 50000)]
    assert _balance(api, "tools") == 120000
    for year, rest in ((2027, 60000), (2028, 0)):
        api.post("/fiscal-years", {"year": year})
        api.adjust("depreciation", year)
        assert _balance(api, "tools", year) == rest


def test_startup_costs(api: Api) -> None:
    entry = api.entry("startup_costs", "owner_contribution", 300000, "2026-01-01")
    fields = _asset(
        name="開業費",
        account_code="startup_costs",
        asset_class="DEFERRED",
        acquired_on="2026-01-01",
        service_started_on="2026-01-01",
        acquisition_amount=300000,
        treatment="DEFERRED_OPTIONAL",
        useful_life_years=None,
        acquisition_entry_id=entry["id"],
        usages=[],
    )
    asset = api.post("/fixed-assets", fields)
    # 額を決めていなければ、償却しない。計算したことは残す
    plan = api.get("/fiscal-years/2026/adjustments/depreciation")
    assert (plan["entries"], plan["status"]) == ([], "MISSING")
    assert api.adjust("depreciation")["status"] == "CURRENT"
    path = f"/fixed-assets/{asset['id']}"
    over = {**fields, "optional_amounts": [{"year": 2026, "amount": 300001}]}
    assert api.put(path, over, 422)["code"] == "invalid_asset"
    api.put(path, {**fields, "optional_amounts": [{"year": 2026, "amount": 120000}]})
    api.adjust("depreciation")
    assert _balance(api, "startup_costs") == 180000
    problem = api.post(f"{path}/disposal", {"kind": "RETIRED", "disposed_on": "2026-12-31"}, 409)
    assert problem["code"] == "not_disposable"
    # 均等償却に変え、廃業すると、残りの全額を償却する
    api.put(path, {**fields, "treatment": "DEFERRED_EQUAL"})
    assert api.adjust("depreciation")["registered"][0]["amount"] == 60000
    api.patch("/fiscal-years/2026", {"closed_business_on": "2026-08-31"})
    assert api.get("/fiscal-years/2026/adjustments/depreciation")["status"] == "STALE"
    assert api.adjust("depreciation")["registered"][0]["amount"] == 300000


def test_bank_receipt_can_match_the_sale(api: Api, source: Any, april: bytes) -> None:
    entry = _buy(api, day="2026-01-10")
    asset = api.post(
        "/fixed-assets",
        _asset(
            acquired_on="2026-01-10",
            service_started_on="2026-01-10",
            acquisition_entry_id=entry["id"],
            usages=[],
        ),
    )
    sold = api.post(
        f"/fixed-assets/{asset['id']}/disposal",
        {
            "kind": "SOLD",
            "disposed_on": "2026-04-28",
            "proceeds_amount": 98790,
            "cash_account_code": "ordinary_deposit",
        },
    )
    api.upload(april)
    receipt = next(t for t in api.get("/transactions")["items"] if t["direction"] == "IN")
    path = f"/transactions/{receipt['id']}"
    found = api.get(f"{path}/suggestions")["existing_entry_candidates"]
    assert found[0]["id"] in {e["id"] for e in sold["disposal"]["entries"]}
    api.post(f"{path}/posting", {"existing_entry_id": found[0]["id"]})
    assert api.get(path)["status"] == "posted"


def test_register_file(api: Api, desk: Any) -> None:
    api.adjust("depreciation")
    response = api.client.get(
        "/api/books/v1/fiscal-years/2026/ledgers/fixed-asset-register?format=csv"
    )
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [(r["内容"], r["償却費"], r["未償却残高"]) for r in rows] == [
        ("使用の開始", "", "150000"),
        ("償却 6 か月", "5025", "144975"),
    ]
    assert rows[0]["資産"] == "作業机（工具器具備品、数量 1）"


def test_closed_year_protects_the_register(api: Api, desk: Any) -> None:
    api.adjust("depreciation")
    api.answer_all()
    api.close()
    path = f"/fixed-assets/{desk['id']}"
    keep = _asset(acquisition_entry_id=desk["acquisition_entry_id"])
    problem = api.put(path, {**keep, "acquisition_amount": 140000}, 409)
    assert (problem["code"], problem["fields"]) == ("asset_in_use", ["acquisition_amount"])
    half = [{"business_num": 1, "business_den": 2, "valid_from": "2026-07-01"}]
    assert api.put(path, {**keep, "usages": half}, 409)["code"] == "asset_in_use"
    # 名前と、次の年からの割合は変えられる
    split = [
        {**keep["usages"][0], "valid_to": "2026-12-31"},
        {"business_num": 1, "business_den": 2, "valid_from": "2027-01-01"},
    ]
    changed = api.put(path, {**keep, "name": "机", "usages": split})
    assert (changed["name"], len(changed["usages"])) == ("机", 2)
    assert api.post(f"{path}/void", {"reason": "x"}, 409)["code"] == "asset_in_use"
    # 締めた年分の償却が増える登録は、使い始めが帳簿より前でも断る
    for started in ("2026-12-01", "2020-04-01"):
        body = _asset(acquired_on=started, service_started_on=started, usages=[])
        problem = api.post("/fixed-assets", body, 409)
        assert (problem["code"], problem["years"]) == ("year_closed", [2026])
    for sql in (
        "UPDATE fixed_asset SET treatment = 'EXPENSE'",
        "UPDATE depreciation SET months = 1",
        "DELETE FROM depreciation",
        "DELETE FROM fixed_asset",
    ):
        with pytest.raises(IntegrityError), api.services.database.write() as c:
            c.execute(text(sql))


# 家事按分


def _rule(**extra: Any) -> dict[str, Any]:
    return {
        "account_code": "communication",
        "business_num": 80,
        "business_den": 100,
        "timing": "YEAR_END",
        "basis_note": "使う時間",
        "valid_from": "2026-01-01",
        **extra,
    }


def test_year_end_apportionment(api: Api) -> None:
    path = "/fiscal-years/2026/adjustments/apportionment"
    assert api.get(path)["status"] == "NONE"
    partner = api.post("/partners", {"name": "架空通信"})["id"]
    api.post("/apportionment-rules", _rule())
    api.post("/apportionment-rules", _rule(partner_id=partner, business_num=50))
    for amount in (5501, 5502):
        api.entry("communication", "cash", amount, "2026-04-10")
    line = {"side": "DEBIT", "account_code": "communication", "amount": 1001, "partner_id": partner}
    api.post(
        "/journal-entries",
        {
            "entry_date": "2026-05-01",
            "lines": [line, {"side": "CREDIT", "account_code": "cash", "amount": 1001}],
        },
    )
    # 打ち消した仕訳は、合計で 0 になる
    mistake = api.entry("communication", "cash", 9999, "2026-05-02")
    api.post(f"/journal-entries/{mistake['id']}/reverse", {"reason": "x"})

    entry = api.adjust("apportionment")["registered"][0]
    # 11,003 × 80% = 8,802（切り捨て）、残り 2,201。1,001 × 50% = 500、残り 501
    assert sorted(_lines(entry)) == [
        ("CREDIT", "communication", 501),
        ("CREDIT", "communication", 2201),
        ("DEBIT", "owner_draw", 2702),
    ]
    credit = next(x for x in entry["lines"] if x["amount"] == 2201)
    assert credit["tax_category_code"] == "purchase_taxable_standard"
    assert (credit["tax_date"], credit["invoice_status"]) == ("2026-04-10", "TRANSITIONAL")
    # 按分の仕訳を、もう一度按分しない
    assert api.get(path)["status"] == "CURRENT"
    api.entry("communication", "cash", 1000, "2026-06-01")
    assert api.get(path)["status"] == "STALE"


def test_apportionment_keeps_tax_treatments_apart(api: Api) -> None:
    api.post("/apportionment-rules", _rule())
    for tax in ({}, {"invoice_status": "QUALIFIED"}, {"tax_category_code": "purchase_exempt"}):
        line = {"side": "DEBIT", "account_code": "communication", "amount": 100, **tax}
        api.post(
            "/journal-entries",
            {
                "entry_date": "2026-05-01",
                "lines": [line, {"side": "CREDIT", "account_code": "cash", "amount": 100}],
            },
        )
    # 経過措置の割合が、2026-10-01 に変わる
    api.entry("communication", "cash", 100, "2026-10-01")
    planned = api.get("/fiscal-years/2026/adjustments/apportionment")["entries"][0]
    credits = [x for x in planned["lines"] if x["side"] == "CREDIT"]
    assert [x["amount"] for x in credits] == [20, 20, 20, 20]
    assert len({(x["tax_category_code"], x["invoice_status"], x["tax_date"]) for x in credits}) == 4


def test_entry_timing_splits_the_suggestion(api: Api, source: Any, april: bytes) -> None:
    api.post("/apportionment-rules", _rule(account_code="utilities", timing="ENTRY"))
    api.post(
        "/posting-rules",
        {
            "name": "電気",
            "counterparty_pattern": "カクウデンリヨク",
            "account_code": "utilities",
            "auto_post": True,
        },
    )
    assert api.upload(april)["auto_posted_count"] == 1
    entry = api.get("/journal-entries")["items"][0]
    assert _lines(entry) == [
        ("DEBIT", "utilities", 6912),
        ("DEBIT", "owner_draw", 1728),
        ("CREDIT", "ordinary_deposit", 8640),
    ]
    # 支払いのときに分けたものは、年末には按分しない
    assert api.get("/fiscal-years/2026/adjustments/apportionment")["status"] == "NONE"


def test_amount_is_split_by_the_applicable_rule(api: Api) -> None:
    path = "/apportionment-rules/applicable"
    partner = api.post("/partners", {"name": "架空通信"})["id"]
    values = {"timing": "ENTRY", "valid_to": "2026-06-30"}
    general = api.post("/apportionment-rules", _rule(**values))
    own = api.post("/apportionment-rules", _rule(**values, partner_id=partner, business_num=50))

    def applicable(day: str = "2026-06-30", **query: str) -> Any:
        found = api.get(path, account_code="communication", date=day, **query)["rule"]  # type: ignore[arg-type]
        return found and found["id"]

    assert applicable() == general["id"]
    assert applicable(partner_id=partner) == own["id"]
    assert applicable(day="2026-07-01") is None
    # 取引先の割合が年末の按分なら、科目の割合も使わない
    api.patch(f"/apportionment-rules/{own['id']}", {"timing": "YEAR_END"})
    assert applicable(partner_id=partner) is None

    assert api.get(f"/apportionment-rules/{general['id']}/split", amount=5501) == {
        "business_amount": 4400,
        "private_amount": 1101,
        "private_account_code": "owner_draw",
    }
    api.get("/apportionment-rules/unknown/split", 404, amount=100)


def test_apportionment_rules_are_checked(api: Api) -> None:
    for account in ("cash", "depreciation"):
        problem = api.post("/apportionment-rules", _rule(account_code=account), 422)
        assert problem["code"] == "invalid_apportionment_rule"
    rule = api.post("/apportionment-rules", _rule())
    overlap = _rule(valid_from="2026-07-01")
    assert api.post("/apportionment-rules", overlap, 409)["code"] == "apportionment_rule_overlap"
    path = f"/apportionment-rules/{rule['id']}"
    api.patch(path, {"valid_to": "2026-06-30"})
    api.post("/apportionment-rules", overlap)
    problem = api.patch(path, {"business_num": 200}, 422)
    assert problem["code"] == "invalid_apportionment_rule"

    api.answer_all()
    api.close()
    assert api.patch(path, {"business_num": 10}, 409)["code"] == "used_in_closed_year"
    late = _rule(account_code="utilities")
    assert api.post("/apportionment-rules", late, 409)["code"] == "used_in_closed_year"
    last = api.get("/apportionment-rules")["items"][-1]
    api.patch(f"/apportionment-rules/{last['id']}", {"valid_to": "2026-12-31"})
    api.post("/apportionment-rules", _rule(business_num=10, valid_from="2027-01-01"))
