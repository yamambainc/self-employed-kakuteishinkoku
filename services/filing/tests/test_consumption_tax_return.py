"""消費税の申告書と付表の、控えと転記の一覧。"""

import io
from datetime import date
from typing import Any

import pytest
from books.domain import consumption_tax as tax
from conftest import SETTINGS
from filing.forms.definition import load
from pypdf import PdfReader
from taxrules import RuleBook, read_rules

YEAR = "/filing-years/2026"
REPORT = "consumption-tax-return"
TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空 太郎",
    "name_kana": "カクウ タロウ",
    "postal_code": "100-0000",
    "address": "東京都千代田区架空町1-2-3",
    "birth_date": "1990-01-01",
    "tax_office": "麹町",
}
TAXABLE = {**SETTINGS, "consumption_tax_method": "STANDARD", "taxable_from": "2026-01-01"}


def _import(api: Any, books: Any, kind: str = "FINAL", **settings: Any) -> None:
    """税込の売上 3,300,000 円と、経過措置の経費 100,000 円の決算を取り込む。

    国税は 3,000,000 × 7.8% - 5,672 = 228,300、地方消費税は 64,300。
    """
    books.put("/fiscal-years/2026/settings", {**TAXABLE, **settings})
    books.answer_all()
    books.entry("cash", "sales", 300_000, "2026-05-01")
    if kind == "FINAL":
        if books.get("/fiscal-years/2026/adjustments/consumption-tax")["status"] == "MISSING":
            books.adjust("consumption-tax")
        books.close()
    api.import_closing(kind)


def _values(api: Any) -> dict[str, str]:
    pages = api.get(f"{YEAR}/transcription/{REPORT}")["pages"]
    found: dict[str, str] = {}
    for page in pages:
        for line in page["lines"]:
            found.setdefault(line["label"], line["copy_text"])
    return found


def _pdf(api: Any, expect: int = 200) -> Any:
    response = api.client.get(f"{api.prefix}{YEAR}/reports/{REPORT}.pdf")
    assert response.status_code == expect, response.text
    return response


def _text(response: Any) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)


def test_final_return_does_not_wait_for_the_filing(api: Any, books: Any) -> None:
    _import(api, books)
    missing = api.get(f"{YEAR}/transcription/{REPORT}", 422)
    assert missing["code"] == "required_field_missing"
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)
    # 所得税の確認に答えていなくても、確定版になる
    shown = api.get(f"{YEAR}/transcription/{REPORT}")
    assert (shown["state"], shown["title"]) == ("FINAL", "消費税及び地方消費税の申告書（一般用）")
    assert [p["title"] for p in shown["pages"]] == [
        "第一表",
        "第二表 課税標準額等の内訳書",
        "付表 1-3",
        "付表 2-3",
    ]
    found = _values(api)
    assert found["① 課税標準額"] == "3000000"
    assert found["⑨ 差引税額"] == "228300"
    assert found["⑳ 譲渡割額 納税額"] == "64300"
    assert found["㉖ 消費税及び地方消費税の合計（納付又は還付）税額"] == "292600"
    assert found["課税期間（自）"] == "2026年1月1日"
    text = _text(_pdf(api))
    assert "確認用" not in text
    assert "提出には使えません" in text
    listed = api.get(f"{YEAR}/reports")["consumption_tax"]
    assert (listed["blocked"], listed["not_made"], listed["document_id"]) == ([], [], None)


def test_trial_return_is_a_preview(api: Any, books: Any) -> None:
    _import(api, books, "TRIAL")
    # 見出しが空でも、確かめられる
    assert api.get(f"{YEAR}/transcription/{REPORT}")["state"] == "PREVIEW"
    text = _text(_pdf(api))
    assert "確認用" in text
    assert "試算" in text


def test_outdated_closing_is_not_final(api: Any, books: Any) -> None:
    _import(api, books)
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)
    books.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    assert api.get(f"{YEAR}/transcription/{REPORT}")["state"] == "PREVIEW"


def test_finalizing_keeps_the_return(api: Any, books: Any) -> None:
    _import(api, books)
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)
    for code in ("UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"):
        api.post(f"{YEAR}/confirmations", {"code": code, "answer": "NONE"})
    api.post(f"{YEAR}/finalize", {"acknowledged": []})
    listed = api.get(f"{YEAR}/reports")
    assert listed["consumption_tax"]["document_id"]
    assert all(r["document_id"] for r in listed["reports"])
    assert "292,600" in _text(_pdf(api))
    assert api.services.inspect() == {}


def test_stopped_calculation_has_no_return(api: Any, books: Any) -> None:
    books.put("/fiscal-years/2026/settings", {**TAXABLE, "tax_accrued_in": "NEXT_YEAR"})
    books.answer_all()
    body = {"code": "OTHER_TAXABLE_SALES", "answer": "EXISTS"}
    books.post("/fiscal-years/2026/confirmations", body)
    books.close()
    api.import_closing()
    assert api.get(f"{YEAR}/transcription/{REPORT}", 409)["code"] == (
        "consumption_tax_not_calculated"
    )
    assert _pdf(api, 409)
    [blocked] = api.get(f"{YEAR}/reports")["consumption_tax"]["blocked"]
    assert blocked["code"] == "consumption_tax_not_calculated"


def test_exempt_year_has_no_return(filled: Any) -> None:
    assert filled.get(f"{YEAR}/reports")["consumption_tax"] is None
    problem = filled.get(f"{YEAR}/transcription/{REPORT}", 409)
    assert problem["code"] == "report_not_applicable"


def test_refund_shows_the_statement_and_the_account(api: Any, books: Any) -> None:
    books.post(
        "/journal-entries",
        {
            "entry_date": "2026-06-01",
            "lines": [
                {"side": "DEBIT", "account_code": "supplies", "amount": 6_600_000,
                 "invoice_status": "QUALIFIED"},
                {"side": "CREDIT", "account_code": "owner_contribution", "amount": 6_600_000},
            ],
        },
    )  # fmt: skip
    _import(api, books)
    account = {
        "bank_name": "架空銀行",
        "branch_name": "本店",
        "account_type": "ORDINARY",
        "account_number": "0000000",
    }
    api.post(f"{YEAR}/filing-inputs", {**TAXPAYER, "refund_account": account})
    [made] = api.get(f"{YEAR}/reports")["consumption_tax"]["not_made"]
    assert "還付申告" in made["name"]
    found = _values(api)
    assert found["⑧ 控除不足還付税額"] == "239672"
    assert found["㉖ 消費税及び地方消費税の合計（納付又は還付）税額"] == "-307271"
    assert "架空銀行" in found["還付される税金の受取口座"]


# 決算の欄と、様式の定義の対応


def _line(side: Any, gross: int, kind: Any = "STANDARD", **changes: Any) -> tax.TaxLine:
    day = date(2026, 5, 1)
    is_taxable = changes.get("treatment", "TAXABLE") == "TAXABLE"
    return tax.TaxLine(
        **{
            "side": side,
            "treatment": "TAXABLE",
            "entry_date": day,
            "tax_date": day,
            "gross": gross,
            "rate_kind": kind if is_taxable else None,
            "invoice_status": "QUALIFIED" if side == "PURCHASE" and is_taxable else None,
            **changes,
        }
    )


def _all_lines(categories: tuple[int, ...]) -> tuple[tax.TaxLine, ...]:
    """どの種類の行もある年分。"""
    found = []
    for kind in ("STANDARD", "REDUCED_FOOD"):
        for i, category in enumerate(categories, start=1):
            found.append(_line("SALE", 3_300_000 * i, kind, simplified_category=category))
        found += [
            _line("SALE_RETURN", 110_000, kind, simplified_category=categories[0]),
            _line("PURCHASE", 1_100_000, kind),
            _line("PURCHASE", 220_000, kind, invoice_status="TRANSITIONAL", partner_key="a"),
            _line("BAD_DEBT", 55_000, kind),
            _line("BAD_DEBT_RECOVERY", 33_000, kind),
        ]
    found += [
        _line("SALE", 500_000, treatment="EXPORT", simplified_category=None),
        _line("SALE", 10_000, treatment="EXEMPT", simplified_category=None),
    ]
    return tuple(found)


@pytest.mark.parametrize(
    ("method", "uses_special", "categories"),
    [
        (tax.Method.STANDARD, False, (5,)),
        (tax.Method.STANDARD, True, (5,)),
        (tax.Method.SIMPLIFIED, False, (5,)),
        (tax.Method.SIMPLIFIED, True, (5,)),
        (tax.Method.SIMPLIFIED, False, (1, 2)),
        (tax.Method.SIMPLIFIED, False, (1, 2, 3, 4, 5, 6)),
    ],
)
def test_every_value_of_the_closing_has_a_field(
    method: tax.Method, uses_special: bool, categories: tuple[int, ...]
) -> None:
    """決算が渡す値のうち、様式の定義に欄の無いものが残らないこと。"""
    data = tax.TaxInput(
        year=2026,
        method=method,
        taxable_from=date(2026, 1, 1),
        lines=_all_lines(categories),
        uses_special=uses_special,
        base_period_sales=9_000_000,
        inventory=(tax.InventoryAdjustment(110_000, "STANDARD", date(2025, 12, 1)),)
        if method is tax.Method.STANDARD and not uses_special
        else (),
        interim_national=10_000,
        interim_local=2_800,
    )
    result = tax.calculate(data, RuleBook(read_rules()))
    assert isinstance(result, tax.TaxResult)
    placed = {c.value for f in load() if f.report == REPORT for c in f.cells()}
    for sheet, cells in tax.sheets(result).items():
        for code in cells:
            assert f"sheets.{sheet}.{code}" in placed


def test_period_is_the_calendar_year_even_when_registered_midway(api: Any, books: Any) -> None:
    """国税庁の 2 割特例用の手引きの記載例。集計は登録日からでも、欄には暦年を書く。"""
    _import(api, books, taxable_from="2026-05-01")
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)
    found = _values(api)
    assert (found["課税期間（自）"], found["課税期間（至）"]) == ("2026年1月1日", "2026年12月31日")
    # 4 月の売上 3,000,000 円は入らない
    assert found["① 課税標準額"] == "272000"
