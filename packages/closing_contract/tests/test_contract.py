"""契約の版、行の一覧、作る側の検査。"""

import json
from typing import Any

import pytest
from closing_contract import (
    REPORT_LINES,
    VERSION,
    ClosingContent,
    UnsupportedVersionError,
    decode,
    destination,
    encode,
    find_final_problems,
    find_problems,
)
from pydantic import ValidationError


def _content(**changes: Any) -> dict[str, Any]:
    """売上 1,000、仕入 300、通信費 200 の、最小の決算。"""
    partner = {
        "name": "架空商事",
        "address": None,
        "registration_no": None,
        "corporate_number": None,
    }
    data: dict[str, Any] = {
        "contract_version": VERSION,
        "year": 2026,
        "kind": "FINAL",
        "period": {
            "start": "2026-01-01",
            "end": "2026-12-31",
            "is_opened": False,
            "is_closed": False,
        },
        "settings": {
            "return_type": "BLUE",
            "other_taxable_sales": "NONE",
            "consumption_tax_method": "EXEMPT",
            "consumption_tax_special_code": None,
            "taxable_from": None,
            "tax_accounting": "INCLUDED",
            "invoice_registration_no": None,
            "invoice_registered_on": None,
        },
        "bookkeeping": {
            "is_double_entry": True,
            "first_posted_at": None,
            "last_posted_at": None,
        },
        "income_statement": {
            "rows": [
                {"report_line": "SALES", "amount": 1000, "accounts": []},
                {"report_line": "PURCHASES", "amount": 300, "accounts": []},
                {
                    "report_line": "EXPENSE_EXTRA",
                    "amount": 200,
                    "accounts": [{"name": "新聞図書費", "amount": 200}],
                },
            ],
            "income_before_deductions_amount": 500,
            "monthly": [
                {
                    "month": i,
                    "sales_amount": 1000 if i == 1 else 0,
                    "purchases_amount": 300 if i == 2 else 0,
                }
                for i in range(1, 13)
            ],
            "reduced_rate_sales_amount": 0,
            "reduced_rate_purchases_amount": 0,
        },
        "balance_sheet": {
            "rows": [
                {
                    "report_line": "CASH",
                    "opening_amount": 100,
                    "closing_amount": 590,
                    "accounts": [],
                },
                {
                    "report_line": "OWNER_DRAW",
                    "opening_amount": 0,
                    "closing_amount": 10,
                    "accounts": [],
                },
                {
                    "report_line": "CAPITAL",
                    "opening_amount": 100,
                    "closing_amount": 100,
                    "accounts": [],
                },
            ],
            "income_amount": 500,
        },
        "breakdowns": {
            "sales_by_partner": [{"partner": partner, "amount": 1000}],
            "purchases_by_partner": [{"partner": None, "amount": 300}],
            "depreciation": [],
            "wages": [],
            "rents": [],
            "interests": [],
            "professional_fees": [],
            "bad_debt_allowance": None,
        },
        "withholdings": [],
        "asset_disposals": [],
        "consumption_tax": {
            "status": "EXEMPT",
            "reason": None,
            "liability_checked": True,
            "base_period_sales_amount": None,
            "interim_national_amount": None,
            "interim_local_amount": None,
            "method": None,
            "special_code": None,
            "annual_amount": None,
            "balance_amount": None,
            "result": None,
        },
        "tax_rules": [],
        "traces": [],
    }
    return {**data, **changes}


def _changed(path: str, value: Any) -> ClosingContent:
    data = _content()
    target: Any = data
    *parents, last = path.split(".")
    for name in parents:
        target = target[int(name) if name.isdigit() else name]
    target[int(last) if last.isdigit() else last] = value
    return ClosingContent.model_validate(data)


def test_valid_content_has_no_problem() -> None:
    content = ClosingContent.model_validate(_content())
    assert find_problems(content) == []
    assert find_final_problems(content) == []
    assert decode(encode(content)) == content


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("balance_sheet.rows.0.closing_amount", 591, "期末の貸借"),
        ("balance_sheet.rows.0.opening_amount", 101, "期首の貸借"),
        ("income_statement.income_before_deductions_amount", 501, "その年の損益"),
        ("income_statement.rows.1.amount", 301, "行の合計"),
        ("income_statement.monthly.0.sales_amount", 999, "月別の合計と、売上金額"),
        ("income_statement.monthly.1.purchases_amount", 299, "月別の合計と、仕入金額"),
        ("breakdowns.sales_by_partner.0.amount", 999, "取引先別の合計と、売上金額"),
        ("breakdowns.purchases_by_partner.0.amount", 299, "取引先別の合計と、仕入金額"),
        ("income_statement.rows.2.accounts.0.amount", 199, "追加した科目"),
    ],
)
def test_mismatch_is_found(path: str, value: int, message: str) -> None:
    assert any(message in x for x in find_problems(_changed(path, value)))


@pytest.mark.parametrize(
    ("line", "message"),
    [("DEPRECIATION", "償却費"), ("WAGES", "給料賃金"), ("RENT", "地代家賃")],
)
def test_final_needs_the_breakdowns(line: str, message: str) -> None:
    content = _changed("income_statement.rows.2.report_line", line)
    assert any(message in x for x in find_final_problems(content))


def test_interest_breakdown_is_not_more_than_the_account() -> None:
    row = {
        "partner": {
            "name": "架空商事",
            "address": None,
            "registration_no": None,
            "corporate_number": None,
        },
        "closing_debt_amount": 0,
        "interest_amount": 1,
        "expense_amount": 1,
    }
    content = _changed("breakdowns.interests", [row])
    assert any("利子割引料" in x for x in find_final_problems(content))


def test_unknown_items_and_types_are_rejected() -> None:
    for changes in ({"extra": 1}, {"year": "2026"}, {"kind": "DRAFT"}):
        with pytest.raises(ValidationError):
            ClosingContent.model_validate(_content(**changes))
    with pytest.raises(ValidationError):
        _changed("income_statement.rows.0.report_line", "UNKNOWN")


@pytest.mark.parametrize("version", ["3.0", "2.1", "1.2", "0.9", "x", ""])
def test_unknown_version_is_rejected(version: str) -> None:
    raw = encode(ClosingContent.model_validate(_content(contract_version=version)))
    with pytest.raises(UnsupportedVersionError):
        decode(raw)


def test_destinations_exist() -> None:
    for code in REPORT_LINES:
        assert destination(code, "BLUE") == code
        moved = destination(code, "WHITE")
        assert moved is None or not REPORT_LINES[moved].is_blue_only


# 古い版の内容


def _old(version: str, **tax: Any) -> bytes:
    data = json.loads(encode(ClosingContent.model_validate(_content(contract_version=version))))
    for name in ("method", "special_code", "annual_amount", "balance_amount", "result"):
        del data["consumption_tax"][name]
    data["consumption_tax"] |= tax
    return json.dumps(data).encode()


def test_content_before_the_consumption_tax_items_is_read() -> None:
    """1.0 の決算は、消費税の計算の項目が無くても読める。"""
    tax = decode(_old("1.0")).consumption_tax
    assert (tax.method, tax.annual_amount, tax.result, tax.v1_values) == (None, None, None, {})


@pytest.mark.parametrize(
    ("form", "method"), [("GENERAL", "STANDARD"), ("SIMPLIFIED", "SIMPLIFIED"), (None, None)]
)
def test_values_of_1_1_are_passed_on(form: str | None, method: str | None) -> None:
    """1.1 の決算が持つ欄の値は、解釈せずにそのまま渡す。版の番号も変えない。"""
    values = {"X-1": {"A01": 1, "B01": "98.3"}}
    raw = _old(
        "1.1", form=form, special_code=None, annual_amount=1, balance_amount=-2, values=values
    )
    content = decode(raw)
    tax = content.consumption_tax
    assert content.contract_version == "1.1"
    assert (tax.method, tax.annual_amount, tax.balance_amount) == (method, 1, -2)
    assert (tax.result, tax.v1_values) == (None, values)


def test_values_of_old_versions_are_not_written() -> None:
    content = ClosingContent.model_validate(_content())
    assert b"v1_values" not in encode(content)


def test_missing_result_is_rejected() -> None:
    """今の版では、作る側が項目を省けない。"""
    data = json.loads(encode(ClosingContent.model_validate(_content())))
    del data["consumption_tax"]["result"]
    with pytest.raises(ValidationError):
        decode(json.dumps(data).encode())
