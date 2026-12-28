"""税マスタの参照。"""

from datetime import date

import pytest
from books.store.tax import CODES
from books.usecase.context import Context
from conftest import Api
from taxrules import RuleMissingError, TransactionDate, codes


def test_only_the_rules_of_this_service_are_listed(api: Api) -> None:
    items = api.get("/tax-rules")["items"]
    assert {x["code"] for x in items} == {c.code for c in CODES}
    assert "income_tax_rate" not in {x["code"] for x in items}


def test_every_period_is_shown_with_its_source(api: Api) -> None:
    rule = api.get("/tax-rules/consumption_tax_special_ratio")
    assert (rule["name"], rule["date_basis"]) == ("2割特例と3割特例の控除割合", "TAX_YEAR")
    assert rule["rounding_text"] == "1 円未満切捨て"
    first, second = rule["sets"]
    assert (first["valid_to"], second["valid_from"]) == ("2026-12-31", "2027-01-01")
    [row] = first["rows"]
    assert (row["name"], row["rate"], row["text"]) == ("2 割特例", {"num": 80, "den": 100}, "80%")
    assert first["source_url"].startswith("https://")

    found = api.get("/tax-rules/consumption_tax_special_ratio", date="2027-06-01")["sets"]
    assert [x["valid_from"] for x in found] == ["2027-01-01"]
    assert api.get("/tax-rules/consumption_tax_special_ratio", date="2040-01-01")["sets"] == []
    assert api.get("/tax-rules/income_tax_rate", 404)["code"] == "not_found"


def test_years_are_in_numeric_order(api: Api) -> None:
    [found] = api.get("/tax-rules/straight_line_rate")["sets"]
    assert [x["name"] for x in found["rows"][:3]] == ["2 年", "3 年", "4 年"]
    assert found["rows"][-1]["name"] == "50 年"


def test_rules_are_reused_only_in_one_operation(api: Api) -> None:
    """1 つの操作の中で使い回しても、値の変わる日の前後で、その日の値になる。"""
    before, after = date(2026, 9, 30), date(2026, 10, 1)
    # 税マスタにある消費税率の、最初の日とその前の日
    unknown, first = date(2019, 9, 30), date(2019, 10, 1)
    with api.services.database.read() as connection:
        ctx = Context(connection, "ui")
        for _ in range(2):
            for day, percent in ((before, 80), (after, 70)):
                on = TransactionDate(day)
                ratio = ctx.rules.find(codes.TRANSITIONAL_CREDIT_RATIO, on).ratio()
                assert ratio.num * 100 == percent * ratio.den
            assert ctx.rules.consumption_rate(first, "STANDARD").ratio.num == 1000
            with pytest.raises(RuleMissingError):
                ctx.rules.consumption_rate(unknown, "STANDARD")
        assert ctx.acting_as("rule:x").rules is ctx.rules
        assert Context(connection, "ui").rules is not ctx.rules
