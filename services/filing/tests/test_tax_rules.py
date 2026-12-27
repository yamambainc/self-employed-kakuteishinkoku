"""税マスタの参照と、計算の根拠に出す値。"""

from typing import Any

from filing.store.tax import CODES


def test_only_the_rules_of_this_service_are_listed(empty: Any) -> None:
    items = empty.get("/tax-rules")["items"]
    assert {x["code"] for x in items} == {c.code for c in CODES}
    rate = empty.get("/tax-rules/income_tax_rate", date="2026-12-31")
    assert [x["text"] for x in rate["sets"][0]["rows"]][:2] == ["5%", "10% − 97,500 円"]


def test_basis_shows_the_used_value(filled: Any) -> None:
    rows = {x["code"]: x for x in filled.get("/filing-years/2026/calculation")["rows"]}
    rules = [r for x in rows.values() for s in x["steps"] for r in s["rules"]]
    rate = next(r for r in rules if r["code"] == "income_tax_rate")
    assert rate["name"] == "所得税率"
    assert "%" in rate["text"]
    blue = next(r for r in rules if r["code"] == "blue_special_deduction")
    assert "円" in blue["text"]
    rounding = next(r for r in rules if r["code"] == "taxable_income_rounding")
    assert rounding["text"] == "1,000 円未満切捨て"
