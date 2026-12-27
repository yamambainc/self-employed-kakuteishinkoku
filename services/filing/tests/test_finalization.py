"""申告の確定、解除、書類。"""

import io
from typing import Any

import pytest
from filing.forms.definition import find_problems, load
from pypdf import PdfReader

YEAR = "/filing-years/2026"
INPUTS = f"{YEAR}/filing-inputs"
CHECK = f"{YEAR}/finalization-check"


def blockers(api: Any, year: int = 2026) -> dict[str, str]:
    items = api.get(f"/filing-years/{year}/finalization-check")["items"]
    return {i["code"]: i["message"] for i in items if i["status"] == "BLOCKER"}


def finalize(api: Any, year: int = 2026, *acknowledged: str, expect: int | None = None) -> Any:
    body = {"acknowledged": list(acknowledged)}
    return api.post(f"/filing-years/{year}/finalize", body, expect)


def pdf(api: Any, report: str = "income-tax-return", expect: int = 200, **params: Any) -> Any:
    path = f"{api.prefix}{YEAR}/reports/{report}.pdf"
    response = api.client.get(path, params=params)
    assert response.status_code == expect, response.text
    return response


def text(response: Any) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)


def reopen_and_change(books: Any) -> None:
    books.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    books.entry("supplies", "ordinary_deposit", 1_000, "2026-06-10")
    books.answer_all()
    books.close()


def test_filing_is_finalized_and_reports_are_kept(filled: Any, books: Any) -> None:
    checked = filled.get(CHECK)
    assert (checked["can_finalize"], checked["acknowledgements"]) == (True, [])
    assert finalize(filled)["filing_year"]["state"] == "FINALIZED"
    listed = filled.get(f"{YEAR}/reports")
    assert (listed["state"], listed["blocked"]) == ("FINAL", [])
    assert [r["report"] for r in listed["reports"]] == ["blue-return", "income-tax-return"]
    assert all(r["document_id"] for r in listed["reports"])
    assert filled.services.inspect() == {}
    assert len(filled.get("/backups")["items"]) == 1

    response = pdf(filled)
    assert response.headers["X-Closing-Status"] == "UP_TO_DATE"
    page = PdfReader(io.BytesIO(response.content)).pages[0]
    assert page.mediabox.height > page.mediabox.width
    assert "提出には使えません" in text(response)
    assert "確認用" not in text(response)
    assert "2,250,000" in text(response)

    assert finalize(filled, expect=409)["code"] == "filing_finalized"
    assert (
        filled.post(f"{YEAR}/closing-imports", {"kind": "TRIAL"}, 409)["code"] == "filing_finalized"
    )
    assert (
        filled.post(INPUTS, {"type": "PREPAYMENT", "amount": 1}, 409)["code"] == "filing_finalized"
    )


def test_changed_closing_needs_confirmation_before_output(filled: Any, books: Any) -> None:
    finalize(filled)
    before = pdf(filled).content
    reopen_and_change(books)
    problem = pdf(filled, expect=409).json()
    assert (problem["code"], problem["closing_status"]) == ("closing_outdated", "NEWER_AVAILABLE")
    kept = pdf(filled, acknowledged_closing_status="NEWER_AVAILABLE")
    # 帳簿が変わっても、保存した控えは変わらない
    assert kept.content == before
    filled.transport.is_down = True
    assert pdf(filled).headers["X-Closing-Status"] == "UNKNOWN"


def test_unfinalizing_keeps_the_old_run(filled: Any, books: Any) -> None:
    finalize(filled)
    filled.post(f"{YEAR}/unfinalize", {}, 400)
    result = filled.post(f"{YEAR}/unfinalize", {"reason": "直すため"})
    assert result["filing_year"]["state"] == "OPEN"
    assert filled.post(f"{YEAR}/unfinalize", {"reason": "x"}, 409)["code"] == "filing_not_finalized"
    assert "確認用" in text(pdf(filled))
    reopen_and_change(books)
    assert "closing_not_latest" in blockers(filled)
    filled.import_closing()
    finalize(filled)
    with filled.services.database.read() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM calculation_run").scalar() == 2
        assert c.exec_driver_sql("SELECT count(*) FROM generated_report").scalar() == 4


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda api, books: books.post("/fiscal-years/2026/reopen", {"reason": "x"}),
         "closing_not_latest"),
        (lambda api, books: (books.post("/fiscal-years/2026/reopen", {"reason": "x"}),
            api.import_closing("TRIAL")), "closing_not_final"),
        (lambda api, books: api.post(f"{YEAR}/confirmations",
            {"code": "UNSUPPORTED_INCOME", "answer": "EXISTS"}), "confirmation_conflict"),
        (lambda api, books: api.put(f"{YEAR}/settings", {"electronic_books": "SUPERIOR"}),
         "unanswered_confirmations"),
        (lambda api, books: api.post(INPUTS, {"type": "FAMILY", "name": "花子",
            "relation": "OTHER", "birth_date": "2015-04-01"}), "not_calculable"),
        # 決算に無い専従者給与
        (lambda api, books: api.post(INPUTS, {"type": "FAMILY", "name": "花子",
            "relation": "SPOUSE", "birth_date": "1991-04-01", "income_amount": 0,
            "is_family_employee": True, "worked_months": 12, "salary_amount": 1}),
         "verification_failed"),
    ],
)  # fmt: skip
def test_unfinished_work_blocks(filled: Any, books: Any, change: Any, code: str) -> None:
    change(filled, books)
    assert code in blockers(filled)
    problem = finalize(filled, expect=409)
    assert problem["code"] == "finalization_blocked"
    assert code in {b["code"] for b in problem["blockers"]}


def test_books_must_be_running_to_finalize(filled: Any) -> None:
    filled.transport.is_down = True
    assert "closing_not_latest" in blockers(filled)
    assert finalize(filled, expect=503)["code"] == "books_unavailable"


def test_unsupported_answers_stop_every_form(api: Any) -> None:
    api.import_closing("TRIAL")
    api.post(
        INPUTS,
        {
            "type": "TAXPAYER",
            "name": "架空 太郎",
            "name_kana": "カクウ タロウ",
            "postal_code": "100-0000",
            "address": "東京都千代田区架空町1-2-3",
            "birth_date": "1990-01-01",
            "tax_office": "麹町",
        },
    )
    assert pdf(api, expect=409).json()["code"] == "unsupported_items_unconfirmed"
    for code in ("UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"):
        api.post(f"{YEAR}/confirmations", {"code": code, "answer": "NONE"})
    assert "確認用　試算" in text(pdf(api)).replace(" ", "　")
    assert pdf(api, "income-expense-statement", 409).json()["code"] == "report_not_applicable"


def test_transcription_lists_every_field(filled: Any) -> None:
    [first, second] = filled.get(f"{YEAR}/transcription/income-tax-return")["pages"]
    assert (first["title"], second["title"]) == ("第一表", "第二表")
    lines = {x["code"]: x for x in first["lines"] if x["code"]}
    assert (lines["G28"]["text"], lines["G28"]["copy_text"]) == ("3,000,000", "3000000")
    assert lines["G39"]["text"] == "2,250,000"
    assert lines["G51"]["text"] == ""


# 損失


def test_losses_are_recorded_and_restored(filled: Any, books: Any) -> None:
    """2 年分を確定し、新しい年分から順に解除する。"""
    loss = {"origin_year": 2025, "kind": "NET_LOSS", "origin_return_type": "BLUE"}
    filled.post("/loss-carryovers", {**loss, "amount": 3_000_000})
    filled.post(f"{YEAR}/confirmations", {"code": "UNSUPPORTED_LOSS", "answer": "NONE"})
    pages = filled.get(f"{YEAR}/transcription/income-tax-return")["pages"]
    assert [p["title"] for p in pages][2:] == [
        "第四表（一）（損失申告用）",
        "第四表（二）（損失申告用）",
    ]
    lines = {x["label"]: x["text"] for x in pages[3]["lines"]}
    assert lines["前年 青色 前年分までに引ききれなかった損失額"] == "3,000,000"
    assert lines["前年 青色 本年分で差し引く損失額"] == "2,250,000"
    assert lines["前年 青色 翌年分以後に繰り越す損失額"] == "750,000"
    finalize(filled)
    [left] = filled.get("/loss-carryovers")["items"]
    assert left["remaining_amount"] == 750_000
    assert filled.delete(f"/loss-carryovers/{left['id']}", 409)["code"] == "loss_in_use"

    books.post("/fiscal-years", {"year": 2027})
    books.entry("supplies", "ordinary_deposit", 400_000, "2027-04-10")
    books.answer_all(2027)
    books.close(2027)
    filled.post("/filing-years", {"year": 2027})
    filled.import_closing("FINAL", 2027)
    calculated = filled.get("/filing-years/2027/calculation")
    assert calculated["losses_carried_forward"] == [
        {"origin_year": 2025, "kind": "NET_LOSS", "amount": 750_000},
        {"origin_year": 2027, "kind": "NET_LOSS", "amount": 400_000},
    ]
    # 2027 年分の確定申告書の様式には、まだ対応していない
    assert "form_not_available" in blockers(filled, 2027)
    filled.post(f"{YEAR}/unfinalize", {"reason": "x"})
    [left] = filled.get("/loss-carryovers")["items"]
    assert left["remaining_amount"] == 3_000_000


def test_first_loss_can_be_confirmed_and_finalized(filled: Any) -> None:
    """その年に初めて損失が出ても、画面で答える確認に出て、確定できる。"""
    filled.put(f"{YEAR}/settings", {"income_kinds": ["LISTED_STOCK"]})
    stock = {"type": "OTHER_INCOME", "kind": "LISTED_STOCK", "payer_name": "架空証券"}
    filled.post(INPUTS, {**stock, "revenue_amount": 500_000, "expense_amount": 1_000_000})
    path = f"{YEAR}/confirmations"
    assert "UNSUPPORTED_LOSS" in {x["code"] for x in filled.get(path)["items"]}
    answered = filled.post(path, {"code": "UNSUPPORTED_LOSS", "answer": "NONE"})["items"]
    assert {x["code"]: x["answer"] for x in answered}["UNSUPPORTED_LOSS"] == "NONE"
    listed = filled.get(f"{YEAR}/reports")
    assert listed["blocked"] == []
    assert [x["name"][:5] for x in listed["not_made"]] == ["株式等に係", "確定申告書"]
    finalize(filled)
    assert filled.get("/loss-carryovers")["items"][0]["amount"] == 500_000


def test_earlier_year_cannot_be_made_after_finalizing(filled: Any) -> None:
    finalize(filled)
    problem = filled.post("/filing-years", {"year": 2025}, 409)
    assert (problem["code"], problem["years"]) == ("later_year_finalized", [2026])


def test_later_year_and_old_previous_closing(
    filled: Any, books: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    form = next(f for f in load() if f.report == "income-tax-return")
    monkeypatch.setattr(
        "filing.usecase.reports.find",
        lambda report, year: tuple(
            f.model_copy(update={"year_to": 9999}) for f in load() if f.report == report
        ),
    )
    assert form.year_to == 2026
    books.post("/fiscal-years", {"year": 2027})
    books.entry("supplies", "ordinary_deposit", 400_000, "2027-04-10")
    books.answer_all(2027)
    books.close(2027)
    filled.post("/filing-years", {"year": 2027})
    filled.import_closing("FINAL", 2027)
    assert "previous_year_open" in blockers(filled, 2027)
    finalize(filled)
    for item in filled.get("/filing-years/2027/confirmations")["items"]:
        answer = "NONE" if item["code"].startswith("UNSUPPORTED") else "YES"
        filled.post("/filing-years/2027/confirmations", {"code": item["code"], "answer": answer})
    filled.post("/filing-years/2027/confirmations", {"code": "UNSUPPORTED_LOSS", "answer": "NONE"})
    # 前の年分の決算だけをやり直す
    books.post("/fiscal-years/2027/reopen", {"reason": "x"})
    reopen_and_change(books)
    books.answer_all(2027)
    books.close(2027)
    filled.import_closing("FINAL", 2027)
    problem = finalize(filled, 2027, expect=409)
    assert problem["code"] == "acknowledgement_required"
    finalize(filled, 2027, "previous_closing_outdated")
    losses = filled.get("/loss-carryovers")["items"]
    assert [(x["origin_year"], x["source"]) for x in losses] == [(2027, "CALCULATED")]
    problem = filled.post(f"{YEAR}/unfinalize", {"reason": "x"}, 409)
    assert (problem["code"], problem["years"]) == ("later_year_finalized", [2027])
    filled.post("/filing-years/2027/unfinalize", {"reason": "x"})
    assert filled.get("/loss-carryovers")["items"] == []


# 様式の定義


def test_every_line_of_the_closing_has_a_field() -> None:
    assert find_problems(load()) == []
    first = load()[0]
    page = first.pages[0]
    cut = page.model_copy(update={"items": tuple(i for i in page.items if i.label != "⑫ 通信費")})
    broken = first.model_copy(update={"pages": (cut, *first.pages[1:])})
    assert find_problems((broken,)) == ["blue-return に COMMUNICATION の欄が無い"]
    assert find_problems((first, first)) == ["KOA210 の年分が重なっている"]


def test_refund_needs_the_account_to_receive_it(books: Any, request: pytest.FixtureRequest) -> None:
    """還付になるのに受取口座が無ければ、確定できない。"""
    partner = books.post("/partners", {"name": "架空商事"})["id"]
    withheld = {"account_code": "owner_draw_withholding", "partner_id": partner}
    books.post(
        "/journal-entries",
        {
            "entry_date": "2026-06-01",
            "lines": [
                {"side": "DEBIT", **withheld, "amount": 500_000},
                {"side": "CREDIT", "account_code": "cash", "amount": 500_000},
            ],
        },
    )
    api = request.getfixturevalue("filled")
    assert blockers(api) == {"required_fields_missing": "還付金の受取口座"}
    finalize(api, expect=409)
    account = {
        "bank_name": "架空銀行",
        "branch_name": "本店",
        "account_type": "ORDINARY",
        "account_number": "0000000",
    }
    [saved] = api.get(INPUTS)["items"]
    api.put(f"{INPUTS}/{saved['id']}", {**saved["input"], "refund_account": account})
    assert blockers(api) == {}
