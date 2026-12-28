"""消費税の e-Tax のデータ。"""

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from filing.etax import procedures
from filing.etax.builder import read_fields
from filing.etax.procedures import Procedure
from filing.usecase import consumption_tax, etax
from service_platform.problems import Problem

YEAR = "/filing-years/2026"
DATA = f"{YEAR}/etax-data/consumption-tax"
SETTINGS = {
    "return_type": "BLUE",
    "consumption_tax_method": "STANDARD",
    "taxable_from": "2026-01-01",
    "base_period_sales_amount": 12_000_000,
}
TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空　太郎",
    "name_kana": "カクウ　タロウ",
    "postal_code": "100-0000",
    "address": "東京都千代田区架空町１－２－３",
    "birth_date": "1990-01-01",
    "tax_office": "麹町",
    "phone": "03-0000-0000",
}


def _import(
    api: Any, books: Any, sales: tuple[tuple[int, str | None], ...] = (), **more: Any
) -> None:
    """books の決算は、税込の売上 3,000,000 円と経費 100,000 円に、sales を足したもの。"""
    books.put("/fiscal-years/2026/settings", {**SETTINGS, **more})
    books.answer_all()
    for amount, category in sales:
        credit = {"side": "CREDIT", "account_code": "sales", "amount": amount}
        books.post(
            "/journal-entries",
            {
                "entry_date": "2026-05-01",
                "lines": [
                    {"side": "DEBIT", "account_code": "cash", "amount": amount},
                    {**credit, "simplified_category": category},
                ],
            },
        )
    books.adjust("consumption-tax")
    books.close()
    api.import_closing()
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)


SPECIAL = {
    "consumption_tax_special_code": "TWENTY_PERCENT",
    "invoice_registration_no": "T1234567890123",
    "base_period_sales_amount": 5_000_000,
}
SIMPLIFIED = {"consumption_tax_method": "SIMPLIFIED", "simplified_category": "TYPE_5"}
CASES: dict[str, tuple[dict[str, Any], tuple[tuple[int, str | None], ...], set[str]]] = {
    "一般": ({}, (), {"SHA010", "SHB017", "SHB033"}),
    "一般と特例": (SPECIAL, (), {"SHA010", "SHB070"}),
    "簡易課税": (SIMPLIFIED, (), {"SHA020", "SHB047", "SHB067"}),
    "簡易課税で 3 種類の事業": (
        SIMPLIFIED,
        ((2_200_000, "TYPE_1"), (1_100_000, "TYPE_2")),
        {"SHA020", "SHB047", "SHB067"},
    ),
    "簡易課税と特例": ({**SIMPLIFIED, **SPECIAL}, (), {"SHA020", "SHB070"}),
}


def _schema(procedure: Procedure, install: Path, source: str) -> Path:
    root: Path | None = install
    if source == "national":
        folder = os.environ.get("ETAX_SCHEMA_DIR")
        root = Path(folder) if folder else None
    found = procedures.installed(root, procedure) if root else None
    if found is None:
        pytest.skip("国税庁のスキーマを取り込んでいない")
    return found


@pytest.mark.parametrize("source", ["definitions", "national"])
@pytest.mark.parametrize("name", CASES)
def test_every_kind_of_return(api: Any, books: Any, install: Path, name: str, source: str) -> None:
    settings, sales, forms = CASES[name]
    _import(api, books, sales, **settings)
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    [procedure] = [
        p for p in procedures.load()["consumption-tax"] if p.closing_form == found.closing_form
    ]
    made = etax.make(
        etax.consumption_tax_source(found), procedure, _schema(procedure, install, source)
    )
    assert made.problems == []
    assert made.document is not None
    fields = read_fields(made.document)
    assert {form for form, _ in fields} == forms
    text = made.document.decode()
    # 個人は、氏名の欄で NOZEISHA_NM を指す。屋号が無ければ、屋号の欄を作らない
    name_tag, trade_tag = (
        ("AAI00110", "AAI00070") if "SHA010" in forms else ("ABH00110", "ABH00070")
    )
    assert f'<{name_tag} IDREF="NOZEISHA_NM"/>' in text
    assert trade_tag not in text
    assert "DAIHYO" not in text
    assert "BANGO" not in text
    assert '<KAZEI_KIKAN_FROM ID="KAZEI_KIKAN_FROM">' in text
    assert "NENBUN" not in text
    assert made.empty_fields == ["マイナンバー（本人）", "利用者識別番号", "提出年月日"]


@pytest.mark.parametrize("source", ["definitions", "national"])
def test_refund_has_the_account_and_negative_amounts(
    api: Any, books: Any, install: Path, source: str
) -> None:
    books.post(
        "/journal-entries",
        {
            "entry_date": "2026-06-01",
            "lines": [
                {
                    "side": "DEBIT",
                    "account_code": "supplies",
                    "amount": 6_600_000,
                    "invoice_status": "QUALIFIED",
                },
                {"side": "CREDIT", "account_code": "owner_contribution", "amount": 6_600_000},
            ],
        },
    )
    _import(api, books)
    account = {"bank_name": "ゆうちょ銀行", "postal_symbol": "10000", "account_number": "0000000"}
    [item] = api.get(f"{YEAR}/filing-inputs")["items"]
    api.put(f"{YEAR}/filing-inputs/{item['id']}", {**TAXPAYER, "refund_account": account})
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    [procedure] = [p for p in procedures.load()["consumption-tax"] if p.closing_form == "GENERAL"]
    made = etax.make(
        etax.consumption_tax_source(found), procedure, _schema(procedure, install, source)
    )
    assert made.problems == []
    assert made.document is not None
    fields = read_fields(made.document)
    [refund] = fields["SHA010", "AAJ00090"]
    # 第二表では、還付の額を負にする
    assert fields["SHA010", "AAW00010"] == [f"-{refund}"]
    assert int(fields["SHA010", "AAK00130"][0]) < 0
    assert '<AAI00190 IDREF="KANPU_KINYUKIKAN"/>' in made.document.decode()
    assert any("還付申告に関する明細書" in x for x in made.notes)


@pytest.mark.parametrize("source", ["definitions", "national"])
def test_returns_over_the_sales_stop_the_data(
    api: Any, books: Any, install: Path, source: str
) -> None:
    """売上割合が 0〜100% に収まらない年分。値を直さず、作る前に理由を示す。"""
    books.put("/fiscal-years/2026/settings", {**SETTINGS, **SIMPLIFIED})
    returned = {
        "side": "DEBIT",
        "account_code": "sales",
        "amount": 330_000,
        "tax_category_code": "sale_return_taxable_standard",
        "simplified_category": "TYPE_3",
    }
    paid = {"side": "CREDIT", "account_code": "cash", "amount": 330_000}
    books.post("/journal-entries", {"entry_date": "2026-06-01", "lines": [returned, paid]})
    books.answer_all()
    [notice] = books.get("/fiscal-years/2026/consumption-tax")["notices"]
    assert notice.startswith("第 3 種の事業で、返品や値引きが売上を超えています")
    # 注意があっても、締められる
    _import(api, books, ((110_000, "TYPE_3"),), **SIMPLIFIED)
    report = api.get(f"{YEAR}/reports")["consumption_tax"]
    assert (report["notices"], report["blocked"]) == ([notice], [])
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    first = found.values["sheets"]["SHB067-1"]
    assert (first["C03"], first["C05"]) == ("-7.9", "107.9")
    [procedure] = [
        p for p in procedures.load()["consumption-tax"] if p.closing_form == "SIMPLIFIED"
    ]
    made = etax.make(
        etax.consumption_tax_source(found), procedure, _schema(procedure, install, source)
    )
    assert made.document is None
    [problem] = made.problems
    assert problem.field == "事業区分ごとの売上割合"


@pytest.mark.parametrize("source", ["definitions", "national"])
def test_only_category_matches_the_calculation_of_etax(
    api: Any, books: Any, install: Path, source: str
) -> None:
    """付表5-3 の⑤。帳票フィールド仕様書の計算は、④ × 50%（小数点以下切捨て）。

    8% の返品が売上を超えていても、事業区分が 1 つなら、注意を出さずにデータを作れる。
    """
    books.put("/fiscal-years/2026/settings", {**SETTINGS, **SIMPLIFIED})
    cash = {"account_code": "cash", "amount": 216_000}
    returned = {
        "side": "DEBIT",
        "account_code": "sales",
        "amount": 216_000,
        "tax_category_code": "sale_return_taxable_reduced_food",
    }
    lines = [returned, {"side": "CREDIT", **cash}]
    books.post("/journal-entries", {"entry_date": "2026-06-01", "lines": lines})
    _import(api, books, **SIMPLIFIED)
    assert api.get(f"{YEAR}/reports")["consumption_tax"]["notices"] == []
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    [procedure] = [
        p for p in procedures.load()["consumption-tax"] if p.closing_form == "SIMPLIFIED"
    ]
    made = etax.make(
        etax.consumption_tax_source(found), procedure, _schema(procedure, install, source)
    )
    assert made.problems == []
    assert made.document is not None
    fields = read_fields(made.document)
    basis, credit = (int(fields["SHB067", tag][0]) for tag in ("DVB00150", "DVC00030"))
    assert (basis, credit) == (212_706, 106_353)
    assert credit == basis * 50 // 100
    # 事業区分ごとの売上と割合の欄は書かない
    assert not any(form == "SHB067" and tag.startswith("DVD") for form, tag in fields)


def test_missing_schedule_stops_the_data(api: Any, books: Any) -> None:
    _import(api, books)
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    lacking = replace(found, forms=found.forms[:-1])
    with pytest.raises(Problem) as error:
        etax.consumption_tax_source(lacking)
    assert "付表がそろっていません" in error.value.title


@pytest.fixture
def ready(api: Any, books: Any, install: Path) -> Any:
    services = api.client.app.state.services
    api.client.app.state.services = replace(services, schema_dir=install)
    _import(api, books)
    return api


def _download(api: Any, expect: int = 200) -> Any:
    response = api.client.get(api.prefix + DATA)
    assert response.status_code == expect, response.text
    return response


def _status(api: Any) -> Any:
    return api.get(f"{YEAR}/reports")["consumption_tax"]["etax"]


def test_data_is_made_before_the_filing_is_finalized(ready: Any) -> None:
    checked = ready.get(DATA, dry_run=True)
    assert (checked["can_export"], checked["file_name"]) == (True, "2026年分_消費税の申告.xtx")
    assert any("課税売上割合" in x for x in checked["notes"])
    _download(ready, 409)
    made = ready.post(DATA)
    assert made["is_current"]
    fields = read_fields(_download(ready).content)
    # 3,000,000 × 100/110 = 2,727,272 → 千円未満切捨て 2,727,000。税額は 212,706
    assert fields["SHA010", "AAJ00010"] == ["2727000"]
    assert fields["SHA010", "AAJ00020"] == ["212706"]
    assert fields["SHB033", "DTD00000"] == ["100"]
    assert ready.post(DATA)["document_id"] == made["document_id"]
    assert ready.services.inspect() == {}


def test_changed_name_needs_another_file(ready: Any) -> None:
    old = ready.post(DATA)["document_id"]
    [item] = [
        x for x in ready.get(f"{YEAR}/filing-inputs")["items"] if x["input"]["type"] == "TAXPAYER"
    ]
    ready.put(f"{YEAR}/filing-inputs/{item['id']}", {**TAXPAYER, "name": "架空　花子"})
    assert _status(ready) == {**_status(ready), "document_id": old, "is_current": False}
    assert ready.post(DATA)["document_id"] != old
    assert "架空　花子" in _download(ready).content.decode()


def test_outdated_closing_makes_no_data(ready: Any, books: Any) -> None:
    ready.post(DATA)
    books.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    assert ready.post(DATA, None, 409)["code"] == "closing_not_final"
    assert _download(ready, 409).json()["code"] == "closing_not_final"


def test_finalizing_saves_the_data(ready: Any) -> None:
    for code in ("UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"):
        ready.post(f"{YEAR}/confirmations", {"code": code, "answer": "NONE"})
    ready.post(f"{YEAR}/finalize", {"acknowledged": []})
    assert _status(ready)["is_current"]
    _download(ready)
    assert ready.get(f"{YEAR}/reports")["etax"]["is_current"]
