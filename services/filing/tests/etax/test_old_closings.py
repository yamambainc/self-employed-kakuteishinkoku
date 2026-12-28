"""契約の版 1.1 で締めた決算と、確定した申告を、今の版で使えること。

比べる値は、申告書の欄の割り当てが books にあった版で作ったもの。作り方は fixtures/README.md に書く。
"""

import hashlib
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from filing.etax import procedures
from filing.etax.builder import read_fields
from filing.usecase import consumption_tax, etax
from pypdf import PdfReader

FIXTURES = Path(__file__).parents[1] / "fixtures" / "contract-1.1"
YEAR = "/filing-years/2026"
REPORT = "consumption-tax-return"
SETTINGS = {
    "return_type": "BLUE",
    "consumption_tax_method": "STANDARD",
    "taxable_from": "2026-01-01",
    "base_period_sales_amount": 12_345_678,
}
SPECIAL = {
    "consumption_tax_special_code": "TWENTY_PERCENT",
    "invoice_registration_no": "T1234567890123",
    "base_period_sales_amount": 5_000_000,
}
SIMPLIFIED = {"consumption_tax_method": "SIMPLIFIED", "simplified_category": "TYPE_5"}
INTERIM = {"interim_national_amount": 100_000, "interim_local_amount": 28_200}
TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空　太郎",
    "name_kana": "カクウ　タロウ",
    "postal_code": "100-0000",
    "address": "東京都千代田区架空町１－２－３",
    "birth_date": "1990-01-01",
    "tax_office": "麹町",
    "phone": "03-0000-0000",
    "refund_account": {
        "bank_name": "架空銀行",
        "branch_name": "本店",
        "account_type": "ORDINARY",
        "account_number": "0000000",
    },
}

# 借方、貸方、税込の額と、税の列の値
type Entry = tuple[str, str, int, dict[str, Any]]
FOOD_SALE = {"tax_category_code": "sale_taxable_reduced_food"}
FOOD_PURCHASE = {
    "tax_category_code": "purchase_taxable_reduced_food",
    "invoice_status": "QUALIFIED",
}
MIXED: tuple[Entry, ...] = (
    ("cash", "sales", 2_160_555, FOOD_SALE),
    ("sales", "cash", 54_321, {"tax_category_code": "sale_return_taxable_standard"}),
    ("cash", "sales", 500_000, {"tax_category_code": "sale_export"}),
    ("cash", "sales", 77_777, {"tax_category_code": "sale_exempt"}),
    ("supplies", "cash", 333_333, {"invoice_status": "QUALIFIED"}),
    ("purchases", "cash", 432_100, FOOD_PURCHASE),
)
LARGE_PURCHASE: tuple[Entry, ...] = (
    ("supplies", "owner_contribution", 6_600_001, {"invoice_status": "QUALIFIED"}),
)
CASES: dict[str, tuple[dict[str, Any], tuple[Entry, ...]]] = {
    "general": (INTERIM, MIXED),
    "general-refund": (INTERIM, LARGE_PURCHASE),
    "general-special": (SPECIAL, MIXED),
    "simplified": (SIMPLIFIED, ()),
    "simplified-three": (
        {**SIMPLIFIED, **INTERIM},
        (
            ("cash", "sales", 2_200_000, {"simplified_category": "TYPE_1"}),
            ("cash", "sales", 1_100_000, {**FOOD_SALE, "simplified_category": "TYPE_2"}),
        ),
    ),
    "simplified-special": ({**SIMPLIFIED, **SPECIAL}, MIXED),
}


def _close_books(books: Any, name: str) -> None:
    """税込の売上 3,000,000 円と経費 100,000 円に、name の仕訳を足して締める。"""
    settings, entries = CASES[name]
    books.put("/fiscal-years/2026/settings", {**SETTINGS, **settings})
    books.answer_all()
    for debit, credit, amount, tax in entries:
        sides = [("DEBIT", debit), ("CREDIT", credit)]
        lines: list[dict[str, Any]] = [
            {"side": side, "account_code": code, "amount": amount} for side, code in sides
        ]
        # 税の列は、売上か経費の行に付ける
        lines[0 if credit in ("cash", "owner_contribution") else 1] |= tax
        books.post("/journal-entries", {"entry_date": "2026-05-01", "lines": lines})
    books.adjust("consumption-tax")
    books.close()


def _outputs(api: Any, install: Path, *, has_pdf: bool = True) -> dict[str, Any]:
    """取り込んだ決算から作る、書類の値のすべて。"""
    with api.services.database.read() as connection:
        found = consumption_tax.load(api.services_context(connection), 2026)
    [procedure] = [
        p for p in procedures.load()["consumption-tax"] if p.closing_form == found.closing_form
    ]
    path = procedures.installed(install, procedure)
    assert path is not None
    made = etax.make(etax.consumption_tax_source(found), procedure, path)
    assert made.document is not None, made.problems
    shown = api.get(f"{YEAR}/transcription/{REPORT}")
    listed = api.get(f"{YEAR}/reports")["consumption_tax"]
    result = {
        "transcription": {k: shown[k] for k in ("title", "state", "pages")},
        "not_made": listed["not_made"],
        "blocked": listed["blocked"],
        **({"pdf": _pdf_lines(api)} if has_pdf else {}),
        "etax": sorted(
            [form, tag, texts] for (form, tag), texts in read_fields(made.document).items()
        ),
        "etax_notes": made.notes,
        "etax_empty": made.empty_fields,
    }
    return json.loads(json.dumps(result, ensure_ascii=False))  # type: ignore[no-any-return]


def _pdf_lines(api: Any) -> list[str]:
    response = api.client.get(f"{api.prefix}{YEAR}/reports/{REPORT}.pdf")
    assert response.status_code == 200, response.text
    pages = PdfReader(io.BytesIO(response.content)).pages
    # 出力した日時の行だけは、毎回変わる
    return [x for p in pages for x in p.extract_text().splitlines() if "出力" not in x]


def _saved(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf8"))


# 今の版で締めると、直した計算の値になるもの。前の値と、今の値。
# 事業区分が 1 つなら、控除は 212,706 × 50% = 106,353 円。前の版は、切り捨てを 2 回していた
CORRECTED = {"simplified": (106_352, 106_353)}


def _expected(name: str, version: str) -> Any:
    outputs = _saved(name)["outputs"]
    if version == "1.1" or name not in CORRECTED:
        return outputs
    before, after = CORRECTED[name]
    text = json.dumps(outputs, ensure_ascii=False)
    assert str(before) in text
    text = text.replace(str(before), str(after)).replace(f"{before:,}", f"{after:,}")
    return json.loads(text)


def _replace_with_old(books: Any, raw: bytes) -> None:
    """締めた決算を、前の版で作った内容に置き換える。"""
    with sqlite3.connect(books.settings.database_path) as c:
        triggers = c.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'trigger' AND tbl_name = 'closing_snapshot'"
        ).fetchall()
        for (name,) in triggers:
            c.execute(f'DROP TRIGGER "{name}"')
        c.execute(
            "UPDATE closing_snapshot SET content = ?, content_sha256 = ?, contract_version = '1.1'",
            (raw, hashlib.sha256(raw).hexdigest()),
        )


@pytest.mark.parametrize("version", ["1.1", "2.0"])
@pytest.mark.parametrize("name", CASES)
def test_documents_are_the_same_as_before(
    api: Any, books: Any, install: Path, name: str, version: str
) -> None:
    """前の版で締めた決算からも、今の版で締めた決算からも、書類の値が前と同じになる。

    今の版で締めた決算では、直した計算の値だけが変わる。
    """
    saved = _saved(name)
    _close_books(books, name)
    if version == "1.1":
        _replace_with_old(books, saved["content"].encode())
    [listed] = books.get("/fiscal-years/2026/snapshots")["items"]
    assert listed["contract_version"] == version
    api.import_closing()
    assert api.status() == "UP_TO_DATE"
    api.post(f"{YEAR}/filing-inputs", TAXPAYER)
    assert _outputs(api, install) == _expected(name, version)


def test_closing_without_values_asks_to_close_again(api: Any, books: Any) -> None:
    """様式に対応する前の版で締めて、欄の値を持たない決算。"""
    _close_books(books, "general")
    old = json.loads(_saved("general")["content"])
    old["consumption_tax"]["values"] = {}
    _replace_with_old(books, json.dumps(old).encode())
    api.import_closing()
    problem = api.get(f"{YEAR}/transcription/{REPORT}", 409)
    assert problem["code"] == "form_not_available"
    assert "決算を締め直して" in problem["title"]


# 前の版で決算を締め、申告を確定した状態からの更新

# 前の版で確定したときの、決算、入力、結果のハッシュ
INPUT_HASH = "061ff962cd282e286f08839c732a77aeaf51513edd80d7f5dd07731ac4cd7f4f"


def _contents(api: Any, table: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(api.settings.database_path)) as c:
        query = f"SELECT id, contract_version, content, content_sha256 FROM {table} ORDER BY id"
        return c.execute(query).fetchall()


def test_finalized_filing_is_kept(updated: Any, install: Path) -> None:
    books, api = updated
    assert (books.services.problems, api.services.problems) == ({}, {})
    # 保存した内容は、書き換えない
    [snapshot] = _contents(books, "closing_snapshot")
    [imported] = _contents(api, "closing_import")
    assert snapshot[1:] == imported[1:]
    assert (snapshot[1], hashlib.sha256(snapshot[2]).hexdigest()) == ("1.1", snapshot[3])
    # 確定も控えもそのままで、作り直した書類の値も変わらない
    assert api.status() == "UP_TO_DATE"
    listed = api.get(f"{YEAR}/reports")
    assert listed["state"] == "FINAL"
    assert all(x["document_id"] for x in [*listed["reports"], listed["consumption_tax"]])
    assert api.get(f"{YEAR}/calculation")["input_hash"] == INPUT_HASH
    assert api.get(f"{YEAR}/transcription/income-tax-return")["state"] == "FINAL"
    # 控えの PDF は、保存したファイルをそのまま渡す。テストでは、その中身を持たない
    before = _saved("general")["outputs"]
    del before["pdf"]
    assert _outputs(api, install, has_pdf=False) == before


def test_filing_is_finalized_again_without_closing_again(updated: Any, install: Path) -> None:
    _, api = updated
    api.post(f"{YEAR}/unfinalize", {"reason": "直すため"})
    api.post(f"{YEAR}/finalize", {"acknowledged": []})
    assert _outputs(api, install) == _saved("general")["outputs"]


def test_closing_again_after_the_update_uses_the_new_version(updated: Any, install: Path) -> None:
    books, api = updated
    books.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    books.close()
    assert [x["contract_version"] for x in books.get("/fiscal-years/2026/snapshots")["items"]] == [
        "2.0",
        "1.1",
    ]
    assert api.status() == "NEWER_AVAILABLE"
    api.post(f"{YEAR}/unfinalize", {"reason": "直すため"})
    api.import_closing()
    assert _outputs(api, install) == _saved("general")["outputs"]
