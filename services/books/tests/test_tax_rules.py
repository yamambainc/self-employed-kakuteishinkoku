"""税マスタの参照。"""

from books.store.tax import CODES
from conftest import Api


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
