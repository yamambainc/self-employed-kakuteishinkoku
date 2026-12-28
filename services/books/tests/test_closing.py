"""締めの前の検査、締めと解除、決算スナップショット。"""

import hashlib
import io
import json
from collections.abc import Callable
from datetime import date
from typing import Any

import closing_contract as contract
import pytest
from conftest import SETTINGS, Api, MemoryStore
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

YEAR = "/fiscal-years/2026"


def _detail(partner: str, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "RENT",
        "partner_id": partner,
        "property": "事務所",
        "rent_amount": 600000,
        "expense_amount": 600000,
        **extra,
    }


@pytest.fixture
def ready(api: Api) -> Api:
    """1 年分の帳簿と、締める前の作業を済ませた状態。"""
    api.put(
        f"{YEAR}/opening-balances",
        {
            "lines": [
                {"account_code": "ordinary_deposit", "amount": 1000000},
                {"account_code": "accrued_liabilities", "amount": 200000},
            ]
        },
    )
    client = api.post(
        "/partners",
        {
            "name": "架空商事",
            "address": "架空県架空市 1-1",
            "invoice_registrations": [
                {"registration_no": "T1234567890123", "valid_from": "2023-10-01"}
            ],
        },
    )["id"]
    landlord = api.post("/partners", {"name": "架空不動産"})["id"]
    api.post(
        "/invoices",
        {
            "partner_id": client,
            "invoice_no": "A-001",
            "accrual_date": "2026-03-31",
            "total_amount": 1100000,
            "withholding_amount": 102100,
            "sales_lines": [{"amount": 1100000}],
        },
    )
    api.entry("cash", "sales", 50000, "2026-05-01")
    api.entry("communication", "cash", 10000, "2026-05-02")
    api.post(
        "/journal-entries",
        {
            "entry_date": "2026-06-30",
            "lines": [
                {
                    "side": "DEBIT",
                    "account_code": "rent",
                    "amount": 600000,
                    "partner_id": landlord,
                    "tax_category_code": "purchase_taxable_standard",
                },
                {"side": "CREDIT", "account_code": "owner_contribution", "amount": 600000},
            ],
        },
    )
    bought = api.entry("tools", "ordinary_deposit", 150000, "2026-06-20")
    api.post(
        "/fixed-assets",
        {
            "name": "作業机",
            "account_code": "tools",
            "asset_class": "TOOLS",
            "acquired_on": "2026-06-20",
            "service_started_on": "2026-07-01",
            "acquisition_amount": 150000,
            "treatment": "STRAIGHT_LINE",
            "useful_life_years": 15,
            "acquisition_entry_id": bought["id"],
        },
    )
    api.post(
        "/apportionment-rules",
        {
            "account_code": "communication",
            "business_num": 80,
            "business_den": 100,
            "timing": "YEAR_END",
            "basis_note": "使う時間",
            "valid_from": "2026-01-01",
        },
    )
    api.adjust("depreciation")
    api.adjust("apportionment")
    api.post(f"{YEAR}/statement-details", _detail(landlord))
    api.answer_all()
    return api


def _status(api: Api, status: str, year: int = 2026) -> dict[str, str]:
    items = api.get(f"/fiscal-years/{year}/closing-check")["items"]
    return {x["code"]: x["message"] for x in items if x["status"] == status}


def test_close_and_reopen(ready: Api, store: MemoryStore) -> None:
    result = ready.get(f"{YEAR}/closing-check")
    assert result["can_close"], _status(ready, "BLOCKER")
    snapshot = ready.close()["snapshot"]
    assert (snapshot["revision"], snapshot["kind"]) == (1, "FINAL")
    # 1,150,000 - 通信費 8,000 - 家賃 600,000 - 償却 5,025
    assert snapshot["income_before_deductions_amount"] == 536975
    assert ready.get("/fiscal-years")["items"][0]["state"] == "CLOSED"
    assert ready.get(f"{YEAR}/snapshots/current")["id"] == snapshot["id"]

    # 締めた年分は、どの登録も変えられない
    entry = {"debit": "supplies", "credit": "cash"}
    lines = [
        {"side": "DEBIT", "account_code": entry["debit"], "amount": 1},
        {"side": "CREDIT", "account_code": entry["credit"], "amount": 1},
    ]
    body = {"entry_date": "2026-12-31", "lines": lines}
    assert ready.post("/journal-entries", body, 409)["code"] == "year_closed"
    assert ready.put(f"{YEAR}/settings", SETTINGS, 409)["code"] == "year_closed"
    answer = {"code": "OTHER_TAXABLE_SALES", "answer": "NONE"}
    assert ready.post(f"{YEAR}/confirmations", answer, 409)["code"] == "year_closed"
    details = ready.get(f"{YEAR}/statement-details")["items"]
    path = f"{YEAR}/statement-details/{details[0]['id']}"
    assert ready.delete(path, 409)["code"] == "year_closed"
    assert ready.close(expect=409)["code"] == "year_closed"

    # 帳簿とバックアップを保存する
    version = ready.get(f"{YEAR}/snapshots")["items"][0]
    assert len(version["ledgers"]) == 8
    assert len(ready.get("/backups")["items"]) == 1
    response = ready.client.get("/api/books/v1/fiscal-years/2026/ledgers/journal?format=pdf")
    page = PdfReader(io.BytesIO(response.content)).pages[0].extract_text()
    assert "確認用" not in page
    assert hashlib.sha256(response.content).hexdigest() in {
        key.rsplit("/", 1)[1] for key in store.objects
    }

    assert ready.post(f"{YEAR}/reopen", {}, 400)["code"] == "invalid_request"
    reopened = ready.post(f"{YEAR}/reopen", {"reason": "経費の二重計上の訂正"})
    assert "作り直す" in reopened["message"]
    assert ready.get(f"{YEAR}/snapshots/current", 404)["code"] == "no_current_snapshot"
    old = ready.get(f"{YEAR}/snapshots")["items"][0]
    assert old["withdrawn_at"]
    assert old["withdrawn_reason"] == "経費の二重計上の訂正"
    # 取り下げた版も読める
    assert ready.get(f"/snapshots/{snapshot['id']}/content")["year"] == 2026

    again = ready.close()["snapshot"]
    assert (again["revision"], again["content_sha256"]) == (2, snapshot["content_sha256"])
    assert ready.services.inspect() == {}


def test_content(ready: Api) -> None:
    snapshot = ready.close()["snapshot"]
    response = ready.client.get(f"/api/books/v1/snapshots/{snapshot['id']}/content")
    assert hashlib.sha256(response.content).hexdigest() == snapshot["content_sha256"]
    assert response.headers["X-Content-SHA256"] == snapshot["content_sha256"]
    content = contract.decode(response.content)
    assert contract.encode(content) == response.content

    rows = {r.report_line: r.amount for r in content.income_statement.rows if r.amount}
    assert rows == {
        "SALES": 1150000,
        "COMMUNICATION": 8000,
        "DEPRECIATION": 5025,
        "RENT": 600000,
    }
    assert [m.sales_amount for m in content.income_statement.monthly][2:5] == [1100000, 0, 50000]
    sheet = {
        r.report_line: (r.opening_amount, r.closing_amount) for r in content.balance_sheet.rows
    }
    assert sheet == {
        "CASH": (0, 40000),
        "OTHER_DEPOSIT": (1000000, 850000),
        "ACCOUNTS_RECEIVABLE": (0, 1100000),
        "TOOLS": (0, 144975),
        "ACCRUED_LIABILITIES": (200000, 200000),
        "OWNER_DRAW": (0, 2000),
        "OWNER_CONTRIBUTION": (0, 600000),
        "CAPITAL": (800000, 800000),
    }
    sales = content.breakdowns.sales_by_partner
    assert [(x.partner.name if x.partner else None, x.amount) for x in sales] == [
        ("架空商事", 1100000),
        (None, 50000),
    ]
    assert sales[0].partner is not None
    assert sales[0].partner.registration_no == "T1234567890123"
    desk = content.breakdowns.depreciation[0]
    assert (desk.months, desk.rate_num, desk.rate_den, desk.closing_book_amount) == (
        6,
        67,
        1000,
        144975,
    )
    assert content.breakdowns.rents[0].partner.name == "架空不動産"
    withheld = content.withholdings[0]
    assert (withheld.revenue_amount, withheld.withheld_amount, withheld.unreceived_amount) == (
        1100000,
        102100,
        102100,
    )
    assert (content.consumption_tax.status, content.consumption_tax.liability_checked) == (
        "EXEMPT",
        False,
    )
    # 根拠から、税マスタの値と出典をたどれる
    step = next(s for s in content.traces[0].steps if s.rules)
    assert content.tax_rules[step.rules[0]].source_url.startswith("https://")
    # ID と作成日時を入れない
    raw = json.loads(response.content)
    assert snapshot["id"] not in response.text
    assert "created_at" not in raw


# 締めを妨げる条件。1 つずつ、止まることを確かめる


def _enter(api: Api, debit: str, credit: str, amount: int = 1000, **extra: Any) -> Any:
    return api.entry(debit, credit, amount, "2026-12-01", **extra)


def _unposted(api: Api) -> None:
    _source(api)
    api.upload(_statement())


def _statement() -> bytes:
    from conftest import SYNTHETIC

    return (SYNTHETIC / "gmo_aozora_2026-04.csv").read_bytes()


def _source(api: Api) -> Any:
    detected = api.upload(_statement(), 422)["detected"]
    return api.post(
        "/import-sources",
        {
            "name": "口座",
            "nature": "LEDGER",
            "ledger_account_code": "checking_deposit",
            "external_account_hash": detected["external_account_hash"],
        },
    )


def _confirmed_balance(api: Api, amount: int) -> None:
    source = _source(api)
    path = f"/import-sources/{source['id']}/balance-confirmations"
    api.post(path, {"covered_from": "2026-01-01", "as_of": "2026-12-31", "amount": amount})


def _unknown_balance(api: Api) -> None:
    source = _source(api)
    path = f"/import-sources/{source['id']}/balance-confirmations"
    # 期間の明細はそろっているが、年末の残高は確かめていない
    api.post(path, {"covered_from": "2026-01-01", "as_of": "2027-01-31", "amount": 0})


def _add_asset(api: Api, **extra: Any) -> Any:
    fields = {
        "name": "PC",
        "account_code": "tools",
        "asset_class": "TOOLS",
        "acquired_on": "2026-08-01",
        "service_started_on": "2026-08-01",
        "acquisition_amount": 300000,
        "treatment": "SMALL_ASSET_SPECIAL",
        **extra,
    }
    return api.post("/fixed-assets", fields)


def _no_depreciation(api: Api) -> None:
    api.post(f"{YEAR}/reopen", {"reason": "x"}, 409)
    asset = api.get("/fixed-assets")["items"][0]
    api.post(f"/fixed-assets/{asset['id']}/void", {"reason": "x"})
    _add_asset(api)


def _over_special_limit(api: Api) -> None:
    for i in range(8):
        _add_asset(api, name=f"PC {i}", acquisition_amount=360000)
    api.patch(YEAR, {"closed_business_on": "2026-09-30"})


def _allowance(api: Api, base: int, amount: int, detail: int | None = None) -> None:
    _enter(api, "allowance_collective", "bad_debt_allowance", amount)
    api.post(
        f"{YEAR}/statement-details",
        {
            "kind": "BAD_DEBT_ALLOWANCE",
            "collective_base_amount": base,
            "collective_amount": amount if detail is None else detail,
        },
    )


def _set(api: Api, **values: Any) -> None:
    api.put(f"{YEAR}/settings", {**SETTINGS, **values})
    api.answer_all()


def _extra_accounts(api: Api) -> None:
    for i in range(6):
        code = f"extra_{i}"
        account = {
            "code": code,
            "name": f"追加の科目 {i}",
            "report_line": "EXPENSE_EXTRA",
            "default_tax_category": "purchase_taxable_standard",
        }
        api.post("/accounts", account)
        _enter(api, code, "cash", 100)
    _enter(api, "fees", "cash", 100)


BLOCKERS: dict[str, tuple[Callable[[Api], object], str]] = {
    "未仕訳の取引": (_unposted, "unposted_transactions"),
    "明細の欠け": (_source, "missing_statement_periods"),
    "残高の違い": (lambda api: _confirmed_balance(api, 5), "statement_balance_mismatch"),
    "残高が未確認": (_unknown_balance, "balance_not_confirmed"),
    "償却が未登録": (_no_depreciation, "depreciation_not_registered"),
    "償却の作り直し": (_add_asset, "depreciation_outdated"),
    "按分の作り直し": (
        lambda api: _enter(api, "communication", "cash"),
        "apportionment_outdated",
    ),
    "課税事業者": (
        lambda api: _set(api, consumption_tax_method="STANDARD", taxable_from="2026-01-01"),
        "consumption_tax_not_registered",
    ),
    "特例の限度額": (_over_special_limit, "special_limit_exceeded"),
    "台帳との違い": (
        lambda api: _enter(api, "tools", "cash"),
        "asset_register_mismatch",
    ),
    "償却費との違い": (
        lambda api: _enter(api, "depreciation", "cash", kind="ADJUSTMENT"),
        "asset_register_mismatch",
    ),
    "引当金の限度額": (lambda api: _allowance(api, 100000, 5501), "allowance_limit_exceeded"),
    "引当金の内訳": (lambda api: _allowance(api, 200000, 5500, 5000), "details_mismatch"),
    "家賃の内訳": (
        lambda api: _enter_rent(api),
        "details_mismatch",
    ),
    "使えない科目": (
        lambda api: (
            _enter(api, "family_employee_salaries", "cash"),
            _set(api, return_type="WHITE"),
        ),
        "unusable_report_line",
    ),
    "科目の数": (_extra_accounts, "too_many_extra_accounts"),
    "負債の科目の数": (
        lambda api: [
            (
                api.post(
                    "/accounts",
                    {"code": f"debt_{i}", "name": f"負債 {i}", "report_line": "LIABILITY_EXTRA"},
                ),
                _enter(api, "owner_draw", f"debt_{i}", 1),
            )
            for i in range(13)
        ],
        "too_many_extra_accounts",
    ),
    "科目の名前の長さ": (
        lambda api: (
            api.patch("/accounts/fees", {"name": "支払手数料とそのほかの費用"}),
            _enter(api, "fees", "cash"),
        ),
        "extra_account_name_too_long",
    ),
    "設定との違い": (
        lambda api: (_add_asset(api), _set(api, return_type="WHITE")),
        "settings_conflict",
    ),
    "未回答": (
        lambda api: api.put(
            f"{YEAR}/settings", {**SETTINGS, "invoice_registration_no": "T1234567890123"}
        ),
        "unanswered_confirmations",
    ),
    "承認が無い": (
        lambda api: api.post(
            f"{YEAR}/confirmations", {"code": "BLUE_RETURN_APPROVAL", "answer": "NO"}
        ),
        "confirmation_conflict",
    ),
}


def _enter_rent(api: Api) -> None:
    lines = [
        {
            "side": "DEBIT",
            "account_code": "rent",
            "amount": 1000,
            "tax_category_code": "purchase_exempt",
        },
        {"side": "CREDIT", "account_code": "cash", "amount": 1000},
    ]
    api.post("/journal-entries", {"entry_date": "2026-12-01", "lines": lines})


@pytest.mark.parametrize("case", BLOCKERS)
def test_blocker_stops_the_closing(ready: Api, case: str) -> None:
    act, code = BLOCKERS[case]
    assert code not in _status(ready, "BLOCKER")
    act(ready)
    assert code in _status(ready, "BLOCKER")
    problem = ready.close(expect=409)
    assert problem["code"] == "closing_blocked"
    assert code in {x["code"] for x in problem["blockers"]}
    assert all(x["message"] and x["link"] for x in problem["blockers"])
    assert ready.get("/fiscal-years")["items"][0]["state"] == "OPEN"
    assert ready.get(f"{YEAR}/snapshots")["items"] == []


def test_apportionment_must_be_registered(ready: Api) -> None:
    rule = ready.get("/apportionment-rules")["items"][0]
    entry = ready.get(f"{YEAR}/adjustments/apportionment")["registered"][0]
    ready.patch(f"/apportionment-rules/{rule['id']}", {"business_num": 100})
    ready.adjust("apportionment")
    assert ready.get(f"/journal-entries/{entry['id']}")["reversed_by"]
    ready.patch(f"/apportionment-rules/{rule['id']}", {"business_num": 50})
    assert "apportionment_not_registered" in _status(ready, "BLOCKER")


def test_broken_books_cannot_be_closed(ready: Api) -> None:
    """画面と API では作れない、貸借と請求の誤りも止める。"""
    with ready.services.database.write() as c:
        c.exec_driver_sql("DROP TRIGGER journal_line_posted_no_update")
        c.exec_driver_sql(
            "UPDATE journal_line SET amount = amount + 1 WHERE account_code = 'sales'"
        )
    blockers = _status(ready, "BLOCKER")
    assert {"unbalanced", "integrity_problems"} <= set(blockers)


def test_previous_year_and_allowance_come_first(ready: Api) -> None:
    _allowance(ready, 100000, 5500)
    ready.post("/fiscal-years", {"year": 2027})
    ready.answer_all(2027)
    ready.adjust("depreciation", 2027)
    blockers = _status(ready, "BLOCKER", 2027)
    # 前の年分が締まっていないことと、引当金の戻し入れの漏れだけが残る
    assert set(blockers) == {"previous_year_open", "allowance_not_reversed"}
    ready.close()
    ready.entry(
        "bad_debt_allowance",
        "bad_debt_allowance_reversal",
        5500,
        "2027-12-31",
        kind="ADJUSTMENT",
    )
    ready.close(2027)
    # 後の年分から順に解除する
    problem = ready.post(f"{YEAR}/reopen", {"reason": "x"}, 409)
    assert (problem["code"], problem["years"]) == ("later_year_closed", [2027])
    ready.post("/fiscal-years/2027/reopen", {"reason": "x"})
    ready.post(f"{YEAR}/reopen", {"reason": "x"})


def test_rent_suggestion_reflects_the_yearly_apportionment(ready: Api) -> None:
    path = f"{YEAR}/statement-details"
    ready.delete(f"{path}/{ready.get(path)['items'][0]['id']}")
    credit = {"account_code": "rent", "tax_category_code": "purchase_taxable_standard"}
    lines = [
        {"side": "DEBIT", "account_code": "owner_draw", "amount": 360000},
        {"side": "CREDIT", **credit, "amount": 360000},
    ]
    body = {"entry_date": "2026-12-31", "kind": "ADJUSTMENT", "lines": lines}
    ready.post("/journal-entries", body)
    [found] = ready.get(path)["suggestions"]
    assert (found["gross_amount"], found["amount"]) == (600000, 240000)


def test_repeated_apportionment_keeps_the_paid_amount(ready: Api) -> None:
    """按分を登録し直しても、支払った額は変わらない。"""
    path = f"{YEAR}/statement-details"

    def suggested() -> list[tuple[str | None, int, int]]:
        found = [x for x in ready.get(path)["suggestions"] if x["kind"] == "INTEREST"]
        return [(x["partner_id"], x["gross_amount"], x["amount"]) for x in found]

    ready.entry("interest", "ordinary_deposit", 40000, "2026-06-30")
    rule = {
        "account_code": "interest",
        "business_num": 50,
        "business_den": 100,
        "timing": "YEAR_END",
        "basis_note": "使う割合",
        "valid_from": "2026-01-01",
    }
    made = ready.post("/apportionment-rules", rule)
    ready.adjust("apportionment")
    assert suggested() == [(None, 40000, 20000)]
    ready.patch(f"/apportionment-rules/{made['id']}", {"business_num": 40})
    ready.adjust("apportionment")
    assert suggested() == [(None, 40000, 16000)]
    # 支払先が増えると、どの分の按分か決められないので、両方を支払った額で示す
    partner = ready.post("/partners", {"name": "架空金融"})["id"]
    lines = [
        {"side": "DEBIT", "account_code": "interest", "amount": 90000, "partner_id": partner},
        {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 90000},
    ]
    ready.post("/journal-entries", {"entry_date": "2026-07-31", "lines": lines})
    ready.adjust("apportionment")
    assert suggested() == [(partner, 90000, 90000), (None, 40000, 40000)]


def test_rent_without_a_partner_is_suggested(ready: Api) -> None:
    path = f"{YEAR}/statement-details"
    before = ready.get(path)["suggestions"]
    rent = {"account_code": "rent", "tax_category_code": "purchase_exempt", "amount": 50000}
    lines = [
        {"side": "DEBIT", **rent},
        {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 50000},
    ]
    ready.post("/journal-entries", {"entry_date": "2026-06-30", "lines": lines})
    [found] = [x for x in ready.get(path)["suggestions"] if x not in before]
    assert (found["partner_id"], found["gross_amount"], found["amount"]) == (None, 50000, 50000)
    partner = ready.post("/partners", {"name": "架空ビル"})["id"]
    detail = {
        "kind": "RENT",
        "partner_id": partner,
        "property": "事務所",
        "rent_amount": 50000,
        "expense_amount": 50000,
    }
    assert ready.post(path, detail)["suggestions"] == before


def test_reversing_too_much_allowance_is_blocked(ready: Api) -> None:
    _enter(ready, "bad_debt_allowance", "bad_debt_allowance_reversal", 7000)
    assert "7,000 円多く" in _status(ready, "BLOCKER")["allowance_not_reversed"]


@pytest.mark.parametrize(
    ("registered_on", "is_blocked"),
    [("2026-12-31", True), (None, True), ("2027-01-01", False)],
)
def test_registered_business_cannot_close_as_exempt(
    ready: Api, registered_on: str | None, is_blocked: bool
) -> None:
    number = {"invoice_registration_no": "T1234567890123", "invoice_registered_on": registered_on}
    ready.put(f"{YEAR}/settings", {**SETTINGS, **number})
    assert ("registered_as_exempt" in _status(ready, "BLOCKER")) == is_blocked


def test_early_closing_is_noticed(ready: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("books.usecase.closing.today_jst", lambda: date(2026, 12, 30))
    assert "year_not_ended" in _status(ready, "NOTICE")
    monkeypatch.setattr("books.usecase.closing.today_jst", lambda: date(2026, 12, 31))
    assert "year_not_ended" not in _status(ready, "NOTICE")


def test_unexpected_failure_after_closing_is_not_an_error(
    ready: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: Any) -> None:
        raise ValueError

    monkeypatch.setattr("books.usecase.ledger_files.save", fail)
    ready.close()
    assert ready.get(YEAR.replace("/2026", ""))["items"][0]["state"] == "CLOSED"
    # 帳簿の保存に失敗しても、バックアップは取る
    assert len(ready.get("/backups")["items"]) == 1


def test_files_and_backup_can_be_saved_after_a_failure(ready: Api, store: MemoryStore) -> None:
    """保管場所が止まっていても締めは有効で、足りないものが一覧に出ないので、画面が知らせる。"""
    ready.document(b"%PDF-1.7 fictional", kind="OTHER")
    store.is_down = True
    closed = ready.close()["snapshot"]
    assert ready.get(f"{YEAR}/snapshots")["items"][0]["ledgers"] == []
    assert ready.get("/backups")["items"] == []
    # やり直しの失敗は、理由を返す
    assert ready.post("/backups", {}, 503)["code"] == "object_store_unavailable"
    store.is_down = False
    assert len(ready.post(f"{YEAR}/closing-files", {})["items"][0]["ledgers"]) == 8
    ready.post("/backups", {})
    [backup] = ready.get("/backups")["items"]
    assert backup["has_objects"]
    # 画面は、この 2 つの日時を文字列のまま比べる
    assert backup["created_at"] > closed["created_at"]
    assert len(backup["created_at"]) == len(closed["created_at"])


def test_missing_depreciation_of_the_previous_year(ready: Api) -> None:
    ready.post("/fiscal-years", {"year": 2027})
    ready.post("/fiscal-years", {"year": 2028})
    assert "depreciation_not_calculable" in _status(ready, "BLOCKER", 2028)


def test_notices_do_not_stop_the_closing(ready: Api, store: MemoryStore) -> None:
    ready.post(f"{YEAR}/confirmations", {"code": "OTHER_TAXABLE_SALES", "answer": "EXISTS"})
    _enter(ready, "transfer_clearing", "cash")
    ready.put(f"{YEAR}/settings", {**SETTINGS, "base_period_sales_amount": 10000001})
    ready.document(b"%PDF-1.7 a", kind="OTHER")
    store.objects.clear()
    notices = _status(ready, "NOTICE")
    notices.pop("year_not_ended", None)
    assert set(notices) == {
        "other_taxable_sales",
        "expenses_without_document",
        "transfer_clearing",
        "tax_liability_suspected",
        "missing_document_files",
    }
    store.is_down = True
    assert "確かめられません" in _status(ready, "NOTICE")["missing_document_files"]
    # 保管場所が止まっていても締められ、帳簿の保存は後からやり直せる
    ready.close()
    assert ready.get(f"{YEAR}/snapshots")["items"][0]["ledgers"] == []
    store.is_down = False
    saved = ready.post(f"{YEAR}/closing-files")
    assert len(saved["items"][0]["ledgers"]) == 8
    ready.post(f"{YEAR}/closing-files")
    assert len(store.objects) == 8


# 試算


def test_trial_includes_unregistered_adjustments(ready: Api) -> None:
    path = f"{YEAR}/trial-snapshot"
    first = ready.get(path)
    assert (first["id"], first["revision"], first["kind"]) == (None, None, "TRIAL")
    assert first["trial_notes"] == []
    assert first["income_before_deductions_amount"] == 536975
    # 同じ帳簿からは、同じ内容になる
    assert ready.get(path)["content_sha256"] == first["content_sha256"]

    _enter(ready, "communication", "cash", 1000)
    before = ready.get("/journal-entries")["total"]
    changed = ready.get(path)
    assert changed["content_sha256"] != first["content_sha256"]
    # 追加した 1,000 円の 80% だけが、経費になる
    assert changed["income_before_deductions_amount"] == 536175
    assert any("家事按分の仕訳を" in x for x in changed["trial_notes"])
    assert any("家事按分の仕訳の作り直し" in x for x in changed["trial_notes"])
    response = ready.client.get(f"/api/books/v1{path}/content")
    assert response.headers["X-Content-SHA256"] == changed["content_sha256"]
    assert contract.decode(response.content).kind == "TRIAL"
    # 試算は、何も登録しない
    assert ready.get("/journal-entries")["total"] == before
    assert ready.get(f"{YEAR}/adjustments/apportionment")["status"] == "STALE"


def test_trial_needs_calculable_books(ready: Api) -> None:
    path = f"{YEAR}/trial-snapshot"
    _enter(ready, "family_employee_salaries", "cash")
    ready.put(f"{YEAR}/settings", {**SETTINGS, "return_type": "WHITE"})
    problem = ready.get(path, 409)
    assert (problem["code"], problem["reasons"]) == ("trial_not_available", ["専従者給与"])
    ready.post("/fiscal-years", {"year": 2027, "settings": SETTINGS})
    ready.post("/fiscal-years", {"year": 2028})
    assert ready.get("/fiscal-years/2028/trial-snapshot", 409)["code"] == "trial_not_available"


def test_trial_of_a_taxable_year_includes_the_tax(ready: Api) -> None:
    _set(ready, consumption_tax_method="STANDARD", taxable_from="2026-01-01")
    raw = ready.client.get(f"/api/books/v1{YEAR}/trial-snapshot/content").content
    tax = contract.decode(raw).consumption_tax
    assert (tax.status, tax.reason, tax.annual_amount) == ("CALCULATED", None, 49300)


def test_white_return_can_be_closed(ready: Api) -> None:
    _set(ready, return_type="WHITE")
    _enter(ready, "allowance_individual", "bad_debt_allowance", 3000)
    detail = {"kind": "BAD_DEBT_ALLOWANCE", "individual_amount": 3000}
    ready.post(f"{YEAR}/statement-details", detail)
    snapshot = ready.close()["snapshot"]
    content = ready.get(f"/snapshots/{snapshot['id']}/content")
    rows = {r["report_line"]: r for r in content["income_statement"]["rows"]}
    assert rows["EXPENSE_EXTRA"]["accounts"] == [{"name": "貸倒繰入（個別評価）", "amount": 3000}]
    assert "BAD_DEBT_ALLOWANCE_INDIVIDUAL" not in rows


def test_withholding_after_the_closing_is_compared(ready: Api) -> None:
    ready.close()
    ready.post("/fiscal-years", {"year": 2027})
    invoice = ready.get("/invoices", as_of="2027-01-31")["items"][0]
    ready.post(
        "/settlements",
        {
            "settled_on": "2027-01-31",
            "cash_account_code": "cash",
            "allocations": [
                {
                    "invoice_id": invoice["id"],
                    "cash_amount": 1000000,
                    "withholding_amount": 100000,
                }
            ],
        },
    )
    assert ready.get(f"{YEAR}/snapshots")["withholding_difference_amount"] == -2100


# 内訳と確認


def test_details_are_checked(ready: Api) -> None:
    path = f"{YEAR}/statement-details"
    partner = ready.get("/partners")["items"][0]["id"]
    problem = ready.post(path, _detail(partner, expense_amount=600001), 422)
    assert problem["errors"][0]["pointer"] == "/expense_amount"
    assert ready.post(path, _detail("x"), 422)["code"] == "unknown_partner"
    wage = {"kind": "WAGE", "name": "架空 花子", "months": 12, "salary_amount": 100}
    found = ready.post(path, wage)
    check = next(x for x in found["checks"] if x["kind"] == "WAGE")
    assert (check["is_valid"], check["account_amount"], check["detail_amount"]) == (False, 0, 100)
    detail = next(x for x in found["items"] if x["detail"]["kind"] == "WAGE")
    changed = ready.put(f"{path}/{detail['id']}", {**wage, "bonus_amount": 50})
    assert next(x for x in changed["checks"] if x["kind"] == "WAGE")["detail_amount"] == 150
    assert ready.put(f"{path}/{detail['id']}", _detail(partner), 422)["code"] == "invalid_detail"
    ready.delete(f"{path}/{detail['id']}")
    assert ready.get(f"{YEAR}/closing-check")["can_close"]
    # 仕訳の合計より多い報酬
    fee = {
        "kind": "PROFESSIONAL_FEE",
        "partner_id": partner,
        "account_code": "fees",
        "fee_amount": 1,
        "expense_amount": 1,
    }
    ready.post(path, fee)
    assert "details_mismatch" in _status(ready, "BLOCKER")
    _set(ready, return_type="WHITE")
    allowance = {"kind": "BAD_DEBT_ALLOWANCE", "collective_amount": 1}
    assert ready.post(path, allowance, 422)["code"] == "not_allowed_by_setting"


def test_confirmations_are_asked_again(api: Api) -> None:
    path = f"{YEAR}/confirmations"
    assert {x["code"] for x in api.get(path)["items"]} == {
        "BLUE_RETURN_APPROVAL",
        "CONSUMPTION_TAX_NOTICE",
        "OTHER_TAXABLE_SALES",
        "PRIOR_TAXABLE_PERIOD",
    }
    api.answer_all()

    def answers(year: int = 2026) -> dict[str, str | None]:
        items = api.get(f"/fiscal-years/{year}/confirmations")["items"]
        return {x["code"]: x["answer"] for x in items}

    api.put(f"{YEAR}/settings", {**SETTINGS, "invoice_registration_no": "T1234567890123"})
    assert answers()["CONSUMPTION_TAX_NOTICE"] is None
    assert answers()["BLUE_RETURN_APPROVAL"] == "YES"
    wrong = {"code": "BLUE_RETURN_APPROVAL", "answer": "EXISTS"}
    assert api.post(path, wrong, 422)["code"] == "invalid_confirmation"
    # 次の年分では、写した設定を確かめる。前の年分の答えは写さない
    api.post("/fiscal-years", {"year": 2027})
    assert answers(2027) == {
        "COPIED_SETTINGS": None,
        "BLUE_RETURN_APPROVAL": None,
        "CONSUMPTION_TAX_NOTICE": None,
        "OTHER_TAXABLE_SALES": None,
    }


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE closing_snapshot SET content = x'00'",
        "DELETE FROM closing_snapshot",
        "UPDATE closing_snapshot SET withdrawn_at = 'x', withdrawn_at = NULL, revision = 9",
        "UPDATE fiscal_year SET state = 'OPEN'",
        "INSERT OR REPLACE INTO closing_snapshot SELECT * FROM closing_snapshot",
        "UPDATE statement_detail SET amount = 1",
        "DELETE FROM statement_detail",
        "UPDATE fiscal_year_confirmation SET invalidated_at = 'x'",
        "DELETE FROM closing_ledger",
        "DELETE FROM depreciation",
    ],
)
def test_database_protects_a_closed_year(ready: Api, sql: str) -> None:
    ready.close()
    with pytest.raises(IntegrityError), ready.services.database.write() as c:
        c.execute(text(sql))


def test_year_cannot_be_closed_without_a_snapshot(ready: Api) -> None:
    with pytest.raises(IntegrityError), ready.services.database.write() as c:
        c.execute(text("UPDATE fiscal_year SET state = 'CLOSED'"))
