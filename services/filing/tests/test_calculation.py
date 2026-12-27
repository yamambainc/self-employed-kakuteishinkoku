"""取り込んだ決算と申告情報から求める税額。"""

from datetime import date
from typing import Any

import pytest
from taxrules import RuleMissingError

INPUTS = "/filing-years/2026/filing-inputs"
CALCULATION = "/filing-years/2026/calculation"
LOSS = {"origin_year": 2025, "kind": "NET_LOSS", "origin_return_type": "BLUE"}


def rows(result: Any) -> dict[str, int]:
    return {r["code"]: r["amount"] for r in result["rows"]}


def deduct(api: Any, kind: str, amount: int, **extra: Any) -> None:
    body = {"type": "DEDUCTION", "kind": kind, "payee_name": "架空", "amount": amount, **extra}
    api.post(INPUTS, body)


def test_sample_year_matches_the_design(api: Any, books: Any) -> None:
    """画面の見本と同じ年分。控除前 3,150,000 円から、還付 72,900 円になる。"""
    partner = books.post("/partners", {"name": "架空商事"})["id"]
    books.post(
        "/invoices",
        {
            "partner_id": partner,
            "invoice_no": "A-1",
            "accrual_date": "2026-03-31",
            "total_amount": 1_320_000,
            "withholding_amount": 122_520,
            "sales_lines": [{"amount": 1_320_000}],
        },
    )
    books.entry("supplies", "ordinary_deposit", 1_070_000, "2026-06-01")
    books.answer_all()
    books.close()
    api.import_closing()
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
    deduct(api, "SOCIAL_INSURANCE", 206_190)
    deduct(api, "SOCIAL_INSURANCE", 213_810)
    deduct(api, "LIFE_NEW", 96_000)
    deduct(api, "DONATION", 30_000, donation_recipient="HOMETOWN")
    result = api.get(CALCULATION)
    found = rows(result)
    assert found == {
        "closing.income_before_deductions": 3_150_000,
        "incomes.blue_special_deduction": -650_000,
        "incomes.business": 2_500_000,
        "deductions.social_insurance": -420_000,
        "deductions.life_insurance": -40_000,
        "deductions.basic": -1_040_000,
        "deductions.donation": -28_000,
        "deductions.total": -1_528_000,
        "tax.taxable": 972_000,
        "tax.calculated": 48_600,
        "tax.reconstruction": 1_020,
        "settlement.withheld": -122_520,
    }
    assert result["balance_amount"] == -72_900
    assert all(r["steps"] for r in result["rows"])
    blue = next(r for r in result["rows"] if r["code"] == "incomes.blue_special_deduction")
    assert blue["steps"][0]["rules"][0]["source_url"].startswith("https://www.nta.go.jp/")
    conditions = [(c["status"], c["limit_amount"]) for c in result["blue_deduction_conditions"]]
    assert conditions[:2] == [("MET", None), ("MET", None)]
    assert conditions[-1] == ("PREMISE", None)
    # 確認に答えるまでは、金額だけを示す
    assert {b["code"] for b in result["filing_blocked"]} == {"unsupported_items_unconfirmed"}


def test_answers_open_the_forms(filled: Any) -> None:
    assert filled.get(CALCULATION)["filing_blocked"] == []
    filled.post(
        "/filing-years/2026/confirmations",
        {"code": "UNSUPPORTED_TAX_CREDIT", "answer": "EXISTS"},
    )
    assert filled.get(CALCULATION)["filing_blocked"][0]["code"] == "unsupported_items_exist"


def test_missing_information_is_listed(api: Any, books: Any) -> None:
    assert api.get(CALCULATION, 409)["code"] == "closing_not_imported"
    api.import_closing("TRIAL")
    child = {"type": "FAMILY", "name": "花子", "relation": "OTHER", "birth_date": "2015-04-01"}
    made = api.post(INPUTS, child)["items"][0]
    problem = api.get(CALCULATION, 422)
    assert problem["code"] == "filing_input_invalid"
    pointers = [e["pointer"] for e in problem["errors"]]
    assert pointers == ["/taxpayer", f"/filing-inputs/{made['id']}"]


def test_trial_is_calculated_with_its_notes(filled: Any, books: Any) -> None:
    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    filled.import_closing("TRIAL")
    closing = filled.get(CALCULATION)["closing"]
    assert closing["kind"] == "TRIAL"
    assert closing["trial_notes"] == []


def test_input_error_points_to_the_row(filled: Any) -> None:
    first = {"type": "FAMILY", "name": "花子", "relation": "SPOUSE", "birth_date": "1991-01-01"}
    filled.post(INPUTS, {**first, "income_amount": 0})
    young = {
        "type": "FAMILY",
        "name": "次郎",
        "relation": "OTHER",
        "birth_date": "2015-01-01",
        "income_amount": 0,
        "is_family_employee": True,
        "worked_months": 12,
    }
    made = filled.post(INPUTS, young)["items"][-1]
    problem = filled.get(CALCULATION, 422)
    assert [e["pointer"] for e in problem["errors"]] == [f"/filing-inputs/{made['id']}"]


def test_past_loss_is_deducted(filled: Any) -> None:
    before = rows(filled.get(CALCULATION))
    filled.post("/loss-carryovers", {**LOSS, "amount": 300_000})
    result = filled.get(CALCULATION)
    found = rows(result)
    assert found["after_carryover.uses.0.used"] == -300_000
    assert before["tax.taxable"] - found["tax.taxable"] == 300_000
    # 損失があると、対応していないものの確認が増える
    assert "特定非常災害" in result["filing_blocked"][0]["message"]


def test_loss_of_an_open_year_is_carried_to_the_next(filled: Any, books: Any) -> None:
    """前の年分が確定していなければ、その計算から残りを求める。"""
    filled.post("/loss-carryovers", {**LOSS, "amount": 9_000_000})
    left = filled.get(CALCULATION)["losses_carried_forward"]
    assert left == [{"origin_year": 2025, "kind": "NET_LOSS", "amount": 9_000_000 - 2_250_000}]
    books.post("/fiscal-years", {"year": 2027})
    books.entry("ordinary_deposit", "sales", 1_650_000, "2027-04-10")
    filled.post("/filing-years", {"year": 2027})
    filled.import_closing("TRIAL", 2027)
    result = filled.get("/filing-years/2027/calculation")
    assert rows(result)["after_carryover.uses.0.used"] == -1_000_000
    assert result["losses_carried_forward"][0]["amount"] == 5_750_000


def test_entered_loss_of_a_calculated_year_is_not_used(filled: Any, books: Any) -> None:
    """前の年分に決算があれば、その年分の損失は計算で決まる。"""
    filled.post("/loss-carryovers", {**LOSS, "origin_year": 2026, "amount": 500_000})
    books.post("/fiscal-years", {"year": 2027})
    books.entry("ordinary_deposit", "sales", 1_650_000, "2027-04-10")
    filled.post("/filing-years", {"year": 2027})
    filled.import_closing("TRIAL", 2027)
    result = filled.get("/filing-years/2027/calculation")
    assert not any(code.startswith("after_carryover") for code in rows(result))


def test_missing_rule_stops_the_calculation(filled: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any) -> None:
        raise RuleMissingError("income_tax_rate", date(2026, 12, 31))

    monkeypatch.setattr("filing.usecase.calculation.tax.calculate", fail)
    assert filled.get(CALCULATION, 422)["code"] == "tax_rule_missing"
