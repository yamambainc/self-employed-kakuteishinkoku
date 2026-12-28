"""課税事業者の年分の、消費税の計算、精算の仕訳、締め。計算の細部は test_consumption_tax.py。"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import closing_contract as contract
import pytest
from books.domain import consumption_tax as tax
from books.usecase import closing_content, consumption_tax_difference
from books.usecase.consumption_tax_result import to_contract
from books.usecase.context import Context
from conftest import SETTINGS, SYNTHETIC, Api
from consumption_tax_examples import GENERAL, SIMPLIFIED, SPECIAL, pair, run

YEAR = "/fiscal-years/2026"
PLAN = f"{YEAR}/adjustments/consumption-tax"
TAXABLE = {
    **SETTINGS,
    "consumption_tax_method": "STANDARD",
    "taxable_from": "2026-01-01",
    "base_period_sales_amount": 12_000_000,
}
EXCLUDED = {**TAXABLE, "tax_accounting": "EXCLUDED"}


def _enter(api: Api, debit: str, credit: str, amount: int, **line: Any) -> Any:
    """line は、消費税の区分のある側の行に足す項目。"""
    side = "CREDIT" if credit in ("sales", "tools") else "DEBIT"
    lines = [
        {"side": "DEBIT", "account_code": debit, "amount": amount},
        {"side": "CREDIT", "account_code": credit, "amount": amount},
    ]
    for x in lines:
        if x["side"] == side:
            x.update(line)
    return api.post("/journal-entries", {"entry_date": "2026-05-01", "lines": lines})


def _books(api: Api, **settings: Any) -> None:
    """税込の売上 1,100,000 円と、インボイスのある税込の経費 220,000 円。

    国税は 1,000,000 × 7.8% - 200,000 × 7.8% = 62,400、地方消費税は × 22/78 = 17,600。
    """
    api.put(f"{YEAR}/settings", {**TAXABLE, **settings})
    _enter(api, "cash", "sales", 1_100_000)
    _enter(api, "supplies", "cash", 220_000, invoice_status="QUALIFIED")
    api.answer_all()


def _codes(api: Api, status: str) -> set[str]:
    items = api.get(f"{YEAR}/closing-check")["items"]
    return {x["code"] for x in items if x["status"] == status}


def _content(api: Api) -> contract.ClosingContent:
    snapshot = api.close()["snapshot"]
    raw = api.client.get(f"{api.prefix}/snapshots/{snapshot['id']}/content").content
    return contract.decode(raw)


def _lines(plan: Any) -> list[tuple[str, str, int]]:
    return [
        (x["side"], x["account_code"], x["amount"]) for e in plan["entries"] for x in e["lines"]
    ]


def test_tax_included_year(api: Api) -> None:
    _books(api)
    found = api.get(f"{YEAR}/consumption-tax")
    assert found["status"] == "CALCULATED"
    assert (found["totals"]["national_amount"], found["totals"]["local_amount"]) == (62_400, 17_600)
    assert (found["is_taxable"], found["findings"]) == (True, [])
    assert _codes(api, "BLOCKER") == {"consumption_tax_not_registered"}
    planned = api.get(PLAN)
    assert _lines(planned) == [
        ("DEBIT", "taxes_and_dues", 80_000),
        ("CREDIT", "tax_payable", 80_000),
    ]
    assert api.adjust("consumption-tax")["status"] == "CURRENT"

    # 帳簿が変わると、作り直しが要る。精算の仕訳は、計算に入らない
    _enter(api, "cash", "sales", 110_000)
    assert "consumption_tax_outdated" in _codes(api, "BLOCKER")
    assert api.adjust("consumption-tax")["status"] == "CURRENT"

    content = _content(api)
    tax = content.consumption_tax
    assert (tax.status, tax.method, tax.liability_checked) == ("CALCULATED", "STANDARD", True)
    # 1,100,000 × 7.8% - 15,600 = 70,200、地方消費税は 19,800
    assert (tax.annual_amount, tax.balance_amount) == (90_000, 90_000)
    assert tax.result is not None
    assert tax.result.totals.national_amount == 70_200
    assert (tax.result.standard is not None, tax.result.simplified) == (True, None)
    assert [t.kind for t in content.traces] == ["CONSUMPTION_TAX"]
    assert content.income_statement.income_before_deductions_amount == 1_210_000 - 220_000 - 90_000


def test_tax_excluded_year_with_interim_payment(api: Api) -> None:
    _books(
        api,
        tax_accounting="EXCLUDED",
        interim_national_amount=23_400,
        interim_local_amount=6_600,
    )
    account = next(
        a["code"] for a in api.get("/accounts")["items"] if a["system_role"] == "INTERIM_TAX_ASSET"
    )
    assert "interim_tax_mismatch" in _codes(api, "NOTICE")
    _enter(api, account, "cash", 30_000)
    assert "interim_tax_mismatch" in _codes(api, "OK")
    assert sorted(_lines(api.get(PLAN))) == sorted(
        [
            ("DEBIT", "output_tax", 100_000),
            ("CREDIT", "input_tax", 20_000),
            ("CREDIT", account, 30_000),
            ("CREDIT", "tax_payable", 50_000),
        ]
    )
    api.adjust("consumption-tax")
    assert api.get(PLAN)["status"] == "CURRENT"
    assert _codes(api, "BLOCKER") == set()
    content = _content(api)
    # 税抜の売上と経費だけが、損益になる
    assert content.income_statement.income_before_deductions_amount == 800_000
    tax = content.consumption_tax
    assert (tax.annual_amount, tax.balance_amount) == (80_000, 50_000)


def test_tax_can_be_accrued_in_the_next_year(api: Api) -> None:
    _books(api, tax_accrued_in="NEXT_YEAR")
    assert api.get(PLAN)["status"] == "NONE"
    content = _content(api)
    assert content.income_statement.income_before_deductions_amount == 880_000
    assert content.consumption_tax.annual_amount == 80_000


def _difference(api: Api) -> Any:
    return api.get(f"{YEAR}/snapshots")["consumption_tax_difference"]


def _change_calculation(monkeypatch: pytest.MonkeyPatch) -> None:
    """国税の額が 1,000 円増える、別の計算にする。"""
    before = tax.calculate

    def calculate(*args: Any) -> Any:
        result = before(*args)
        return replace(result, totals=replace(result.totals, national=63_400))

    monkeypatch.setattr(tax, "calculate", calculate)


def test_changed_calculation_is_shown_after_closing(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    _books(api)
    api.adjust("consumption-tax")
    assert _difference(api) is None
    closed = _content(api)
    assert _difference(api) is None

    _change_calculation(monkeypatch)
    # 地方消費税は 17,600 円のまま
    shown = _difference(api)
    assert (shown["closed_annual_amount"], shown["current_annual_amount"]) == (80_000, 81_000)
    assert {"name": "差引税額（合計）", "closed": 62_400, "current": 63_400} in shown["items"]
    assert api.get(PLAN)["status"] == "STALE"
    current = api.get(f"{YEAR}/snapshots/current")
    raw = api.client.get(f"{api.prefix}/snapshots/{current['id']}/content").content
    assert contract.decode(raw) == closed

    # 示した順に直すと、違いが無くなる
    api.post(f"{YEAR}/reopen", {"reason": "計算が変わったため"})
    assert _difference(api) is None
    api.adjust("consumption-tax")
    assert _content(api).consumption_tax.annual_amount == 81_000
    assert _difference(api) is None


def test_difference_is_shown_even_without_an_entry(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """翌年の経費にする年分では、作り直す仕訳が無いので、ほかでは気付けない。"""
    _books(api, tax_accrued_in="NEXT_YEAR")
    api.close()
    _change_calculation(monkeypatch)
    assert api.get(PLAN)["status"] == "NONE"
    assert _difference(api)["current_annual_amount"] == 81_000


def _rewrite(api: Api, change: Callable[[Any], None]) -> None:
    """締めた内容を、前の計算で締めたものに置き換える。"""
    with sqlite3.connect(api.settings.database_path) as c:
        names = "SELECT name FROM sqlite_schema WHERE type = 'trigger' AND tbl_name = ?"
        for (name,) in c.execute(names, ("closing_snapshot",)).fetchall():
            c.execute(f'DROP TRIGGER "{name}"')
        [(raw,)] = c.execute("SELECT content FROM closing_snapshot").fetchall()
        content = json.loads(raw)
        change(content)
        c.execute("UPDATE closing_snapshot SET content = ?", (json.dumps(content).encode(),))


def test_credit_can_differ_while_the_tax_is_the_same(api: Api) -> None:
    """事業区分が 1 つの年分を、控除が 1 円少ない前の計算で締めた決算。"""
    _books(api, consumption_tax_method="SIMPLIFIED", simplified_category="TYPE_5")
    api.adjust("consumption-tax")
    api.close()
    assert _difference(api) is None

    def less(content: Any) -> None:
        result = content["consumption_tax"]["result"]
        assert result["totals"]["credit_amount"] == 39_000
        result["totals"]["credit_amount"] = result["rates"][0]["credit_amount"] = 38_999
        simplified = result["simplified"]
        for formula in (*simplified["formulas"], simplified["chosen"]):
            formula["credits"][0]["amount"] = 38_999

    _rewrite(api, less)
    found = _difference(api)
    assert found["closed_annual_amount"] == found["current_annual_amount"]
    assert [x["name"] for x in found["items"]] == [
        "控除対象仕入税額（10%）",
        "控除対象仕入税額（合計）",
        "控除対象仕入税額（原則の計算、10%）",
    ]
    assert {(x["closed"], x["current"]) for x in found["items"]} == {(38_999, 39_000)}
    assert api.get(PLAN)["status"] == "CURRENT"


def test_explanations_are_not_compared(api: Api) -> None:
    """計算の根拠の行と、説明の文だけの違い。"""
    _books(api)
    api.adjust("consumption-tax")
    api.close()

    def fewer_steps(content: Any) -> None:
        [trace] = [x for x in content["traces"] if x["kind"] == "CONSUMPTION_TAX"]
        trace["steps"].pop()
        trace["steps"][0]["formula"] = "前の説明"
        content["consumption_tax"]["reason"] = "前の説明"

    _rewrite(api, fewer_steps)
    assert _difference(api) is None


def test_unknown_past_sales_are_not_a_difference(api: Api) -> None:
    """2 年前の帳簿から求めた基準期間の売上高が、後から取り込んだ明細で分からなくなる。"""
    api.answer_all()
    _enter(api, "cash", "sales", 10_000_001)
    api.close()
    api.post("/fiscal-years", {"year": 2027})
    api.answer_all(2027)
    api.close(2027)
    api.post("/fiscal-years", {"year": 2028})
    settings = {**TAXABLE, "taxable_from": "2028-01-01", "base_period_sales_amount": None}
    api.put("/fiscal-years/2028/settings", settings)
    api.answer_all(2028)
    api.adjust("consumption-tax", 2028)
    api.close(2028)
    path = "/fiscal-years/2028"
    assert api.get(f"{path}/consumption-tax")["base_period_sales_amount"] == 10_000_001

    content = (SYNTHETIC / "gmo_aozora_2026-04.csv").read_bytes()
    detected = api.upload(content, 422, dry_run=True)["detected"]
    api.post(
        "/import-sources",
        {
            "name": "後から足した口座",
            "nature": "LEDGER",
            "ledger_account_code": "time_deposit",
            "external_account_hash": detected["external_account_hash"],
        },
    )
    api.upload(content)
    assert api.get(f"{path}/consumption-tax")["base_period_sales_amount"] is None
    assert api.get(f"{path}/snapshots")["consumption_tax_difference"] is None


@pytest.mark.parametrize(
    ("closed", "current", "expected"),
    [
        (10_000_000, None, None),
        (None, None, None),
        (None, 10_000_000, "分からない"),
        (None, 0, "分からない"),
        (10_000_000, 0, 10_000_000),
    ],
)
def test_unknown_is_not_zero(
    api: Api,
    monkeypatch: pytest.MonkeyPatch,
    closed: int | None,
    current: int | None,
    expected: Any,
) -> None:
    """締めたときに分からなかった額が、今は分かるときは、0 でなく「分からない」と示す。"""

    def item(base: int | None) -> Any:
        return contract.model.ConsumptionTax(
            status="CALCULATED",
            reason=None,
            liability_checked=True,
            base_period_sales_amount=base,
            interim_national_amount=None,
            interim_local_amount=None,
            method="STANDARD",
            special_code=None,
            annual_amount=0,
            balance_amount=0,
            result=None,
        )

    monkeypatch.setattr(closing_content, "consumption_tax_item", lambda *_: (item(current), ()))
    content = contract.ClosingContent.model_construct(year=2026, consumption_tax=item(closed))
    with api.services.database.read() as connection:
        found = consumption_tax_difference.find(Context(connection, "test"), content)
    if expected is None:
        assert found is None
        return
    assert found is not None
    [shown] = found.items
    assert (shown.name, shown.closed, shown.current) == (
        "基準期間の課税売上高",
        expected,
        current,
    )


def _numbers(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    """金額のある場所。税率や事業区分のような、行を見分ける値を除く。"""
    if isinstance(value, dict):
        for key, x in value.items():
            if not key.endswith("_rate") and key not in ("category", "categories"):
                yield from _numbers(x, (*path, key))
    elif isinstance(value, list):
        for i, x in enumerate(value):
            yield from _numbers(x, (*path, i))
    elif isinstance(value, int) and not isinstance(value, bool):
        yield path


@pytest.mark.parametrize("source", [GENERAL, SIMPLIFIED, SPECIAL, pair(1, 5)])
def test_every_value_for_the_return_is_compared(
    api: Api, monkeypatch: pytest.MonkeyPatch, source: Any
) -> None:
    """どの金額が 1 円違っても見つけ、名前を付ける。"""
    result = run(source)
    closed = contract.ClosingContent.model_construct(
        year=2026,
        consumption_tax=contract.model.ConsumptionTax(
            status="CALCULATED",
            reason=None,
            liability_checked=True,
            base_period_sales_amount=1,
            interim_national_amount=2,
            interim_local_amount=3,
            method=result.method.value,
            special_code=None,
            annual_amount=result.totals.annual,
            balance_amount=result.totals.balance,
            result=to_contract(result),
        ),
    )
    values = closed.consumption_tax.model_dump()
    found = list(_numbers(values))
    assert len(found) >= 30
    with api.services.database.read() as connection:
        ctx = Context(connection, "test")
        for path in ((), *found):
            changed = json.loads(json.dumps(values))
            if path:
                *parents, last = path
                place = changed
                for key in parents:
                    place = place[key]
                place[last] += 1
            current = contract.model.ConsumptionTax.model_validate(changed)
            monkeypatch.setattr(
                closing_content, "consumption_tax_item", lambda *_, x=current: (x, ())
            )
            assert (consumption_tax_difference.find(ctx, closed) is not None) == bool(path), path


def test_exempt_year_has_no_difference(api: Api) -> None:
    api.answer_all()
    api.close()
    assert _difference(api) is None


def test_stopped_calculation_needs_an_entry_by_hand(api: Api) -> None:
    _books(api)
    api.post(f"{YEAR}/confirmations", {"code": "OTHER_TAXABLE_SALES", "answer": "EXISTS"})
    found = api.get(f"{YEAR}/consumption-tax")
    assert (found["status"], found["is_stopped"], found["choices"]) == ("NOT_CALCULATED", True, [])
    assert "consumption_tax_stopped" in _codes(api, "NOTICE")
    assert _codes(api, "BLOCKER") == {"consumption_tax_not_registered"}
    planned = api.get(PLAN)
    problem = api.post(PLAN, {"expected_input_hash": planned["input_hash"]}, 409)
    assert problem["code"] == "consumption_tax_not_calculable"
    # 計算を止めていても、試算はできる
    assert api.get(f"{YEAR}/trial-snapshot")["income_before_deductions_amount"] == 880_000
    api.entry(
        "taxes_and_dues",
        "tax_payable",
        95_000,
        "2026-12-31",
        kind="ADJUSTMENT",
        adjustment_type="CONSUMPTION_TAX",
        target_year=2026,
    )
    tax = _content(api).consumption_tax
    assert (tax.status, tax.annual_amount, tax.result) == ("NOT_CALCULATED", None, None)
    assert tax.reason


def test_simplified_method_uses_the_category_of_the_year(api: Api) -> None:
    _books(api, consumption_tax_method="SIMPLIFIED", simplified_category="TYPE_5")
    # 78,000 × (1 - 50%) = 39,000、地方消費税は 11,000
    assert api.get(f"{YEAR}/consumption-tax")["totals"]["annual_amount"] == 50_000
    api.adjust("consumption-tax")
    tax = _content(api).consumption_tax
    assert tax.method == "SIMPLIFIED"
    assert tax.result is not None
    assert tax.result.simplified is not None
    assert [x.category for x in tax.result.simplified.categories] == [5]


def test_changing_the_accounting_method_leaves_wrong_entries(api: Api) -> None:
    _books(api)
    assert "tax_lines_mismatch" in _codes(api, "OK")
    api.put(f"{YEAR}/settings", EXCLUDED)
    assert "tax_lines_mismatch" in _codes(api, "BLOCKER")


def test_inventory_adjustment(api: Api) -> None:
    path = f"{YEAR}/inventory-adjustments"
    body = {
        "kind": "OPENING",
        "description": "期首の在庫",
        "cost_amount": 110_000,
        "rate_kind": "STANDARD",
        "purchased_on": "2025-11-01",
    }
    assert api.post(path, body, 422)["code"] == "not_allowed_by_setting"
    _books(api)
    added = api.post(path, body)["items"][0]
    # 仕入税額が 100,000 × 7.8% = 7,800 増える。62,400 - 7,800 = 54,600、地方消費税は 15,400
    assert api.get(f"{YEAR}/consumption-tax")["totals"]["annual_amount"] == 70_000
    assert api.delete(f"{path}/{added['id']}")["items"] == []
    assert api.delete(f"{path}/{added['id']}", 404)
    assert api.get(f"{YEAR}/consumption-tax")["totals"]["annual_amount"] == 80_000


@pytest.mark.parametrize(
    ("changes", "is_taxable", "finding"),
    [
        ({"base_period_sales_amount": 10_000_001}, True, "免税の設定"),
        (
            {
                "base_period_sales_amount": 10_000_000,
                "specified_period_sales_amount": 10_000_000,
            },
            False,
            None,
        ),
        ({}, None, None),
    ],
)
def test_exempt_year_is_judged(
    api: Api, changes: dict[str, Any], is_taxable: bool | None, finding: str | None
) -> None:
    api.put(f"{YEAR}/settings", {**SETTINGS, **changes})
    api.answer_all()
    found = api.get(f"{YEAR}/consumption-tax")
    assert (found["status"], found["totals"], found["is_taxable"]) == ("EXEMPT", None, is_taxable)
    assert bool(found["findings"]) == bool(finding)
    assert finding is None or finding in found["findings"][0]
    shown = _codes(api, "NOTICE")
    assert ("tax_liability_suspected" in shown) == (is_taxable is not False)


def test_exempt_year_has_no_consumption_tax(api: Api) -> None:
    """免税の年分では、仕訳を分けず、精算も求めない。"""
    api.answer_all()
    entry = _enter(api, "cash", "sales", 1_100_000)
    assert [x["amount"] for x in entry["lines"]] == [1_100_000, 1_100_000]
    planned = api.get(PLAN)
    assert (planned["status"], planned["entries"]) == ("NONE", [])
    assert _codes(api, "BLOCKER") == set()
    content = _content(api)
    tax = content.consumption_tax
    assert (tax.status, tax.method, tax.annual_amount, tax.result) == ("EXEMPT", None, None, None)
    assert content.traces == []
    assert content.income_statement.income_before_deductions_amount == 1_100_000


@pytest.mark.parametrize(
    ("year", "expected"), [(2026, ["TWENTY_PERCENT"]), (2027, ["THIRTY_PERCENT"]), (2030, [])]
)
def test_special_rules_of_a_year(api: Api, year: int, expected: list[str]) -> None:
    assert api.get("/tax-options", year=year)["special_codes"] == expected


# 80% の資産では、税込 88,000 円の分だけに、消費税 8,000 円がかかる
@pytest.mark.parametrize(("business", "expected"), [(100, 100_000), (80, 102_000)])
def test_sold_asset_is_reported_without_the_tax(api: Api, business: int, expected: int) -> None:
    """税抜経理では、譲渡所得の収入に消費税を入れない。"""
    _books(api, tax_accounting="EXCLUDED")
    _enter(api, "tools", "cash", 220_000, invoice_status="QUALIFIED")
    asset = api.post(
        "/fixed-assets",
        {
            "name": "架空の機械",
            "account_code": "tools",
            "asset_class": "TOOLS",
            "acquired_on": "2026-05-01",
            "service_started_on": "2026-05-01",
            "acquisition_amount": 200_000,
            "treatment": "STRAIGHT_LINE",
            "useful_life_years": 5,
            "usages": [{"business_num": business, "business_den": 100, "valid_from": "2026-05-01"}],
        },
    )
    api.post(
        f"/fixed-assets/{asset['id']}/disposal",
        {
            "kind": "SOLD",
            "disposed_on": "2026-08-01",
            "proceeds_amount": 110_000,
            "expense_amount": 0,
            "cash_account_code": "cash",
            "tax_category_code": "sale_taxable_standard",
        },
    )
    for kind in ("depreciation", "consumption-tax"):
        api.adjust(kind)
    [sold] = _content(api).asset_disposals
    assert (sold.business_num, sold.proceeds_amount) == (business, expected)


@pytest.mark.parametrize("accounting", ["INCLUDED", "EXCLUDED"])
def test_changing_to_exempt_shows_the_remaining_entries(api: Api, accounting: str) -> None:
    _books(api, tax_accounting=accounting)
    api.adjust("consumption-tax")
    api.put(f"{YEAR}/settings", SETTINGS)
    api.answer_all()
    assert "consumption_tax_outdated" in _codes(api, "BLOCKER")
    # 登録すると、前の精算を打ち消す
    assert api.adjust("consumption-tax")["status"] == "NONE"
    left = {"tax_lines_mismatch", "consumption_tax_accounts_remain"}
    assert _codes(api, "BLOCKER") == (left if accounting == "EXCLUDED" else set())


def test_past_sales_need_every_transaction_to_be_posted(api: Api, source: Any) -> None:
    """未仕訳の取引があると、売上高が少なく出るので、判定に使わない。"""
    api.answer_all()
    _enter(api, "cash", "sales", 10_000_001)
    api.post("/fiscal-years", {"year": 2027})
    api.post("/fiscal-years", {"year": 2028})
    path = "/fiscal-years/2028/consumption-tax"
    assert api.get(path)["base_period_sales_amount"] == 10_000_001
    api.upload((SYNTHETIC / "gmo_aozora_2026-04_05.csv").read_bytes())
    assert api.get(path)["base_period_sales_amount"] is None


def test_settings_check_lists_the_entries_to_correct(api: Api) -> None:
    """設定の保存は止めず、合わない理由と、直す仕訳を示す。"""
    _books(api)
    path = f"{YEAR}/settings-check"
    assert api.get(path) == {"year": 2026, "items": [], "mismatched_entry_count": 0}
    api.put(f"{YEAR}/settings", EXCLUDED)
    found = api.get(path)
    assert [x["code"] for x in found["items"]] == ["tax_lines_mismatch"]
    assert found["mismatched_entry_count"] == 2
    listed = api.get("/journal-entries", mismatched_year=2026)
    assert listed["total"] == 2
    # 訂正して登録し直すと、一覧から消える
    entry = listed["items"][0]
    lines = [
        {"side": x["side"], "account_code": x["account_code"], "amount": x["amount"]}
        for x in entry["lines"]
    ]
    body = {
        "reason": "経理方式の変更",
        "entry": {"entry_date": entry["entry_date"], "lines": lines},
    }
    api.post(f"/journal-entries/{entry['id']}/correct", body)
    assert api.get("/journal-entries", mismatched_year=2026)["total"] == 1


def test_settings_check_explains_the_conditions(api: Api) -> None:
    _enter(api, "family_employee_salaries", "cash", 100_000)
    blue = {**SETTINGS, "base_period_sales_amount": 10_000_001}
    api.put(f"{YEAR}/settings", {**blue, "return_type": "WHITE"})
    found = {x["code"]: x["message"] for x in api.get(f"{YEAR}/settings-check")["items"]}
    assert found["unusable_report_line"] == "専従者給与"
    assert "課税事業者になる条件" in found["tax_liability_suspected"]
    assert api.get("/journal-entries", mismatched_year=2026)["total"] == 1


def test_purchase_without_an_invoice_is_also_checked(api: Api) -> None:
    """経過措置の仕入れも、分ける額があれば、登録し直す仕訳に入れる。"""
    api.put(f"{YEAR}/settings", TAXABLE)
    _enter(api, "supplies", "cash", 11_000, invoice_status="TRANSITIONAL")
    # 11 円は、消費税 1 円の 80% が切り捨てで 0 円になる。14 円は、1.27 円の 80% で 1 円になる
    for amount in (11, 14):
        _enter(api, "supplies", "cash", amount, invoice_status="TRANSITIONAL")
    api.put(f"{YEAR}/settings", EXCLUDED)
    found = api.get("/journal-entries", mismatched_year=2026)["items"]
    assert {x["amount"] for x in found} == {11_000, 14}


def test_unanswered_question_is_the_only_thing_to_do(api: Api) -> None:
    """答えていないだけの年分では、ツールの外での計算を勧めない。"""
    api.put(f"{YEAR}/settings", TAXABLE)
    _enter(api, "cash", "sales", 1_100_000)
    items = {x["code"]: x for x in api.get(f"{YEAR}/closing-check")["items"]}
    assert items["unanswered_confirmations"]["status"] == "BLOCKER"
    assert "帳簿に無い課税売上げ" in items["unanswered_confirmations"]["message"]
    for code in (
        "consumption_tax_not_calculable",
        "consumption_tax_stopped",
        "consumption_tax_not_registered",
        "other_taxable_sales",
    ):
        assert items[code]["status"] == "OK", code
    found = api.get(f"{YEAR}/consumption-tax")
    assert (found["status"], found["is_stopped"]) == ("NOT_CALCULATED", False)
    assert "答えてください" in found["reasons"][0]


_LOW = {"base_period_sales_amount": 0, "specified_period_sales_amount": 0}


@pytest.mark.parametrize(
    ("answers", "method", "taxable_from", "special"),
    [
        (_LOW, "EXEMPT", None, None),
        # 売上が分からなければ、免税とは言えない
        ({}, None, None, None),
        (
            {"base_period_sales_amount": 10_000_000, "specified_period_sales_amount": 0},
            "EXEMPT",
            None,
            None,
        ),
        ({"base_period_sales_amount": 10_000_001}, "STANDARD", "2026-01-01", None),
        (_LOW | {"is_registered": True}, "STANDARD", "2026-01-01", "TWENTY_PERCENT"),
        # 年の途中の登録では、登録日から
        (
            _LOW | {"is_registered": True, "registered_on": "2026-04-01"},
            "STANDARD",
            "2026-04-01",
            "TWENTY_PERCENT",
        ),
        # 翌年の登録は、この年に影響しない
        (_LOW | {"is_registered": True, "registered_on": "2027-01-01"}, "EXEMPT", None, None),
        # 売上でも課税事業者になる年は、年の初めからで、特例は使えない
        (
            {"base_period_sales_amount": 12_000_000, "is_registered": True}
            | {"registered_on": "2026-04-01"},
            "STANDARD",
            "2026-01-01",
            None,
        ),
        # 売上が分からなければ、特例は判定できないまま返す
        ({"is_registered": True}, "STANDARD", "2026-01-01", "TWENTY_PERCENT"),
        (
            _LOW | {"is_registered": True, "has_simplified_notice": True},
            "SIMPLIFIED",
            "2026-01-01",
            "TWENTY_PERCENT",
        ),
        # 5,000 万円を超える年は、届出があっても本則課税になる
        (
            {"base_period_sales_amount": 50_000_001, "has_simplified_notice": True},
            "STANDARD",
            "2026-01-01",
            None,
        ),
        # 給与が境界額以下なら、特定期間の条件に当たらない
        (
            {"base_period_sales_amount": 0, "specified_period_sales_amount": 11_000_000}
            | {"specified_period_salary_amount": 0},
            "EXEMPT",
            None,
            None,
        ),
    ],
)
def test_settings_from_the_answers(
    api: Api,
    answers: dict[str, Any],
    method: str | None,
    taxable_from: str | None,
    special: str | None,
) -> None:
    found = api.get("/tax-status", year=2026, **answers)
    assert found["consumption_tax_method"] == method
    assert (found["taxable_from"], found["special_code"]) == (taxable_from, special)
    assert found["sales_limit_amount"] == 10_000_000


def test_special_is_undecided_without_the_past_sales(api: Api) -> None:
    """登録だけで課税事業者になっても、過去の売上が無ければ、特例を使えるか分からない。"""
    answers = {"year": 2026, "is_registered": True, "registered_on": "2026-04-01"}
    found = api.get("/tax-status", **answers, specified_period_sales_amount=0)
    assert (found["special_code"], found["is_special_available"]) == ("TWENTY_PERCENT", None)
    assert (found["taxable_from"], found["missing"]) == ("2026-04-01", ["BASE_PERIOD_SALES"])
    decided = api.get("/tax-status", **answers, **_LOW)
    assert (decided["is_special_available"], decided["missing"]) == (True, [])
