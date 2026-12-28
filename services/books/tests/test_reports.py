"""貸借対照表、損益計算書、資産推移、総勘定元帳と、帳簿の出力。"""

import csv
import io
from datetime import date
from typing import Any

import pytest
from books.domain.income_statement import LAYOUTS
from books.types.journal import EntryContent, LineInput
from books.types.years import YearInput
from books.usecase import balances, journal, reports, years
from books.usecase.context import Context
from closing_contract import REPORT_LINES
from conftest import SETTINGS, Api
from hypothesis import given
from hypothesis import strategies as st
from pypdf import PdfReader
from service_platform.sheets import Column, Section, Sheet, to_csv, to_pdf
from test_properties import SHARED

YEAR = {"from": "2026-01-01", "to": "2026-12-31"}


@pytest.fixture
def books(api: Api) -> Api:
    """1 年分の仕訳。売上 300,000、経費 110,000、所得 190,000 になる。"""
    api.put(
        "/fiscal-years/2026/opening-balances",
        {
            "lines": [
                {"account_code": "ordinary_deposit", "amount": 1000000},
                {"account_code": "accrued_liabilities", "amount": 200000},
            ]
        },
    )
    api.entry("ordinary_deposit", "sales", 300000, "2026-02-10", description="売上")
    api.entry("supplies", "ordinary_deposit", 80000, "2026-03-05")
    api.entry("owner_draw", "ordinary_deposit", 50000, "2026-03-31")
    api.entry("ordinary_deposit", "owner_contribution", 10000, "2026-06-01")
    api.entry("tools", "accrued_liabilities", 240000, "2026-06-30")
    api.entry("depreciation", "tools", 30000, "2026-12-31", kind="ADJUSTMENT")
    return api


def _amounts(rows: list[Any]) -> dict[str, int]:
    return {r["account_code"]: r["amount"] for r in rows}


def test_balance_sheet(books: Api) -> None:
    sheet = books.get("/reports/balance-sheet", date="2026-12-31")
    assert _amounts(sheet["debits"]) == {
        "ordinary_deposit": 1180000,
        "tools": 210000,
        "owner_draw": 50000,
    }
    assert _amounts(sheet["credits"]) == {
        "accrued_liabilities": 440000,
        "capital": 800000,
        "owner_contribution": 10000,
    }
    assert sheet["income_amount"] == 190000
    assert (sheet["debit_total"], sheet["credit_total"]) == (1440000, 1440000)
    assert sheet["is_balanced"]
    assert not sheet["is_opening_provisional"]

    early = books.get("/reports/balance-sheet", date="2026-02-10")
    assert early["income_amount"] == 300000
    assert _amounts(early["debits"]) == {"ordinary_deposit": 1300000}


def test_balances_are_carried_to_the_next_year(books: Api) -> None:
    books.post("/fiscal-years", {"year": 2027})
    sheet = books.get("/reports/balance-sheet", date="2027-01-01")
    assert _amounts(sheet["debits"]) == {"ordinary_deposit": 1180000, "tools": 210000}
    # 元入金 800,000 + 所得 190,000 + 事業主借 10,000 - 事業主貸 50,000
    assert _amounts(sheet["credits"]) == {"accrued_liabilities": 440000, "capital": 950000}
    assert sheet["income_amount"] == 0
    assert sheet["is_opening_provisional"]
    # 前の年分を直すと、次の年分の期首も変わる
    books.entry("supplies", "cash", 1000, "2026-12-30")
    after = books.get("/reports/balance-sheet", date="2027-01-01")
    assert _amounts(after["credits"])["capital"] == 949000


def test_reentered_opening_balance_replaces_the_old_one(books: Api) -> None:
    lines = [{"account_code": "ordinary_deposit", "amount": 500000}]
    books.put("/fiscal-years/2026/opening-balances", {"lines": lines})
    sheet = books.get("/reports/balance-sheet", date="2026-01-01")
    assert _amounts(sheet["debits"]) == {"ordinary_deposit": 500000}
    assert _amounts(sheet["credits"]) == {"capital": 500000}
    assert books.get("/reports/ledger", account="capital", **YEAR)["opening_amount"] == 500000


def test_income_statement(books: Api) -> None:
    books.entry("inventory", "closing_inventory", 20000, "2026-12-31", kind="ADJUSTMENT")
    books.entry("purchases", "cash", 50000, "2026-05-01")
    statement = books.get("/reports/income-statement", **YEAR)
    rows = {r["key"]: r for r in statement["rows"]}
    amounts = {k: r["amount"] for k, r in rows.items() if r["amount"]}
    assert amounts == {
        "SALES": 300000,
        "REVENUE": 300000,
        "PURCHASES": 50000,
        "COST_SUBTOTAL": 50000,
        "CLOSING_INVENTORY": 20000,
        "COST_OF_SALES": 30000,
        "GROSS_PROFIT": 270000,
        "SUPPLIES": 80000,
        "DEPRECIATION": 30000,
        "EXPENSES": 110000,
        "PROFIT": 160000,
        "INCOME": 160000,
    }
    assert rows["SUPPLIES"]["monthly"] == [0, 0, 80000, *[0] * 9]
    assert statement["revenue_amount"] == 300000
    assert statement["expense_amount"] == 140000
    assert statement["income_amount"] == 160000

    before = books.get("/reports/income-statement", **YEAR, include_adjustments=False)
    assert before["income_amount"] == 170000
    first = books.get("/reports/income-statement", **{"from": "2026-01-01", "to": "2026-02-28"})
    assert (first["months"], first["income_amount"]) == (["2026-01", "2026-02"], 300000)


def test_white_return_moves_lines_it_does_not_have(books: Api) -> None:
    books.entry("allowance_individual", "bad_debt_allowance", 5000, "2026-12-31")
    books.entry("bad_debt_allowance", "bad_debt_allowance_reversal", 3000, "2026-12-31")
    books.put("/fiscal-years/2026/settings", {**SETTINGS, "return_type": "WHITE"})
    statement = books.get("/reports/income-statement", **YEAR)
    rows = {r["key"]: r["amount"] for r in statement["rows"]}
    assert rows["EXPENSE_EXTRA"] == 5000
    assert rows["OTHER_INCOME"] == 3000
    assert rows["INCOME"] == statement["income_amount"] == 188000


@pytest.mark.parametrize("return_type", ["BLUE", "WHITE"])
def test_layout_has_every_revenue_and_expense_line(return_type: str) -> None:
    lines = [r.key for r in LAYOUTS[return_type] if not r.is_total]
    assert len(lines) == len(set(lines))
    wanted = {k for k, x in REPORT_LINES.items() if x.category in ("REVENUE", "EXPENSE")}
    if return_type == "WHITE":
        wanted -= {"BAD_DEBT_ALLOWANCE_REVERSAL", "BAD_DEBT_ALLOWANCE_INDIVIDUAL"}
    assert set(lines) == wanted


def test_asset_trend(books: Api) -> None:
    books.post("/fiscal-years", {"year": 2027})
    trend = books.get("/reports/asset-trend", **{"from": "2025-11", "to": "2027-02"})
    points = {p["month"]: p for p in trend["points"]}
    # 年分を作っていない月は出さない
    assert next(iter(points)) == "2026-01"
    assert list(points)[-1] == "2027-02"
    assert points["2026-01"]["asset_amount"] == 1000000
    assert points["2026-03"] == {
        "month": "2026-03",
        "asset_amount": 1170000,
        "liability_amount": 200000,
        "net_amount": 970000,
    }
    assert points["2026-12"]["asset_amount"] == points["2027-01"]["asset_amount"] == 1390000
    tools = next(a for a in trend["accounts"] if a["account_code"] == "tools")
    assert tools["amounts"][5:7] == [240000, 240000]
    assert tools["amounts"][11] == 210000

    before = books.get(
        "/reports/asset-trend", **{"from": "2026-12", "to": "2027-01"}, include_adjustments=False
    )
    assert [p["asset_amount"] for p in before["points"]] == [1420000, 1390000]


def test_trend_starts_with_the_books(empty: Api) -> None:
    empty.post(
        "/fiscal-years",
        {
            "year": 2026,
            "settings": SETTINGS,
            "book_start_date": "2026-04-10",
            "is_opening_year": True,
        },
    )
    lines = [{"account_code": "cash", "amount": 500}]
    empty.put("/fiscal-years/2026/opening-balances", {"lines": lines})
    trend = empty.get("/reports/asset-trend", **{"from": "2026-01", "to": "2026-05"})
    assert [(p["month"], p["asset_amount"]) for p in trend["points"]] == [
        ("2026-04", 500),
        ("2026-05", 500),
    ]


def test_ledger(books: Api) -> None:
    ledger = books.get(
        "/reports/ledger", account="ordinary_deposit", **{"from": "2026-03-01", "to": "2026-06-30"}
    )
    assert (ledger["opening_amount"], ledger["closing_amount"]) == (1300000, 1180000)
    assert [r["balance_amount"] for r in ledger["rows"]] == [1220000, 1170000, 1180000]
    assert [r["counter_accounts"] for r in ledger["rows"]] == [
        ["消耗品費"],
        ["事業主貸"],
        ["事業主借"],
    ]
    assert (ledger["debit_total"], ledger["credit_total"]) == (10000, 130000)
    credit = books.get("/reports/ledger", account="sales", **YEAR)
    assert (credit["normal_side"], credit["closing_amount"]) == ("CREDIT", 300000)
    assert books.get("/reports/ledger", 404, account="none", **YEAR)["code"] == "not_found"


@pytest.mark.parametrize(
    "period",
    [
        {"from": "2026-05-01", "to": "2026-04-01"},
        {"from": "2026-05-01", "to": "2027-04-01"},
    ],
)
def test_period_is_checked(books: Api, period: dict[str, str]) -> None:
    for path in ("income-statement", "ledger"):
        problem = books.get(f"/reports/{path}", 422, account="cash", **period)
        assert problem["code"] == "invalid_period"


def _download(api: Api, name: str, kind: str) -> Any:
    response = api.client.get(f"/api/books/v1/fiscal-years/2026/ledgers/{name}?format={kind}")
    assert response.status_code == 200
    return response


def test_ledger_files(books: Api) -> None:
    entry = books.entry("supplies", "cash", 700, "2026-07-01", description="=1+1")
    books.post(f"/journal-entries/{entry['id']}/reverse", {"reason": "誤り"})
    rows = list(
        csv.DictReader(io.StringIO(_download(books, "journal", "csv").content.decode("utf-8-sig")))
    )
    assert len(rows) == 3 + 2 * 8
    mistake = [r for r in rows if r["仕訳番号"] == str(entry["entry_no"])]
    # 数式として計算されないようにする
    assert mistake[0]["摘要"] == "'=1+1"
    assert (mistake[0]["借方"], mistake[1]["貸方"]) == ("700", "700")
    # 訂正前の仕訳と反対仕訳も出し、互いにたどれる
    undone = [r for r in rows if r["打ち消した仕訳"] == str(entry["entry_no"])]
    assert [r["種類"] for r in undone] == ["反対仕訳", "反対仕訳"]

    rows = list(
        csv.DictReader(io.StringIO(_download(books, "ledger", "csv").content.decode("utf-8-sig")))
    )
    deposit = [r for r in rows if r["科目"] == "普通預金"]
    assert (deposit[0]["相手科目"], deposit[0]["残高"]) == ("期首残高", "1000000")
    assert (deposit[-1]["相手科目"], deposit[-1]["残高"]) == ("合計", "1180000")

    response = _download(books, "journal", "pdf")
    assert "%E4%BB%95%E8%A8%B3%E5%B8%B3" in response.headers["content-disposition"]
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)
    for wanted in ("2026 年分 仕訳帳", "確認用", "普通預金", "300,000", "1 ページ"):
        assert wanted in text


def test_long_sheet_repeats_the_header_on_every_page() -> None:
    columns = (Column("番号", 1), Column("金額", 2, is_amount=True), Column("摘要", 5))
    rows = [[i, i * 1000, "長い摘要" * 20] for i in range(200)]
    reader = PdfReader(io.BytesIO(to_pdf(Sheet("見本", columns, [Section("科目", rows)]))))
    assert len(reader.pages) > 3
    for no, page in enumerate(reader.pages, 1):
        text = page.extract_text()
        assert "番号" in text
        assert f"{no} ページ" in text
        assert "確認用" not in text


@pytest.mark.parametrize("text", ["=1", "+1", "-1", "@x", "\tx", "\rx"])
def test_csv_does_not_start_a_formula(text: str) -> None:
    sheet = Sheet("x", (Column("a", 1),), [Section("", [[text], [-1]])])
    rows = list(csv.reader(io.StringIO(to_csv(sheet).decode("utf-8-sig"), newline="")))
    assert rows[1:] == [[f"'{text}"], ["-1"]]


CODES = [
    "cash",
    "tools",
    "borrowings",
    "owner_draw",
    "owner_contribution",
    "sales",
    "rent",
    "closing_inventory",
]
entries = st.lists(
    st.tuples(
        st.sampled_from(CODES),
        st.sampled_from(CODES),
        st.integers(1, 10**6),
        st.integers(1, 12),
        st.sampled_from([2026, 2027]),
        st.sampled_from(["NORMAL", "ADJUSTMENT"]),
    ),
    max_size=12,
)


@SHARED
@given(rows=entries)
def test_reports_agree_with_each_other(api: Api, rows: list[Any]) -> None:
    """どの仕訳でも、貸借が一致し、貸借対照表、損益計算書、資産推移、元帳の金額がそろう。"""
    with api.services.database.rehearse() as connection:
        ctx = Context(connection, "ui")
        years.create_year(ctx, YearInput(year=2027))
        for debit, credit, amount, month, year, kind in rows:
            journal.post(
                ctx,
                EntryContent(
                    entry_date=date(year, month, 15),
                    lines=[
                        LineInput(
                            side=side,
                            account_code=code,
                            amount=amount,
                            tax_category_code="purchase_exempt" if code == "rent" else None,
                        )
                        for side, code in (("DEBIT", debit), ("CREDIT", credit))
                    ],
                ),
                kind=kind,
            )
        for year in (2026, 2027):
            sheet = reports.balance_sheet(ctx, date(year, 12, 31))
            assert sheet.is_balanced
            statement = reports.income_statement_of(
                ctx, date(year, 1, 1), date(year, 12, 31), include_adjustments=True
            )
            assert statement.income_amount == sheet.income_amount
            assert statement.revenue_amount - statement.expense_amount == statement.income_amount
            trend = reports.asset_trend(ctx, f"{year}-12", f"{year}-12", include_adjustments=True)
            assets = sum(x.amount for x in sheet.debits if x.category == "ASSET")
            assert trend.points[0].asset_amount == assets
            books = {x.account_code: x.closing_amount for x in reports.ledgers(ctx, year)}
            for account in (*sheet.debits, *sheet.credits):
                assert books[account.account_code] == account.amount
        following = balances.openings(ctx)[2027]
        assert sum(following.values()) == 0
