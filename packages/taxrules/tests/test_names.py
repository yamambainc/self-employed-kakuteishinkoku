"""画面に出す名前と値の文字。"""

from importlib.resources import files

import pytest
import yaml
from taxrules import names, read_rules

NAMES = yaml.safe_load((files("taxrules") / "names.yaml").read_text(encoding="utf-8"))
RULES = {rule.code: rule for rule in read_rules()}


def test_every_key_has_a_name() -> None:
    """区分を足したときに、名前の付け忘れを見つける。"""
    keys = {
        (code, key)
        for code, rule in RULES.items()
        for found in rule.sets
        for row in found.rows
        for key in (row.key1, row.key2)
        if key
    }
    assert [x for x in sorted(keys) if names.key_name(*x) == x[1]] == []


def test_names_are_only_for_existing_rules() -> None:
    codes = {*NAMES["notes"], *NAMES["number_keys"]}
    codes |= {x.split(".")[0] for x in NAMES["units"]}
    codes |= {x.split(".")[0] for x in NAMES["keys"] if "." in x}
    assert codes <= RULES.keys()


@pytest.mark.parametrize(
    ("code", "key", "expected"),
    [
        ("income_tax_rate", "", "5%"),
        ("local_consumption_tax_ratio", "", "22/78"),
        ("loss_carryover_years", "NET_LOSS", "3 年"),
        ("small_asset_limit", "EXPENSE", "100,000 円"),
        ("depreciation_method", "TOOLS", ""),
    ],
)
def test_value_is_written_with_its_unit(code: str, key: str, expected: str) -> None:
    found = RULES[code].sets[0]
    row = next(r for r in found.rows if r.key1 == key)
    assert names.value_text(code, found.reference(row).values) == expected


def test_reference_shows_the_key_the_band_and_the_formula() -> None:
    found = RULES["income_tax_rate"].sets[0]
    text = names.reference_text("income_tax_rate", found.reference(found.at(2_000_000)).values)
    assert text == "1,950,000 円以上 3,300,000 円未満　10% − 97,500 円"
    # 「超、以下」の表は、その形で書く
    assert names.band_text(4_890_001, 6_550_001) == "4,890,000 円超 6,550,000 円以下"
    assert names.band_text(0, None) == ""
    found = RULES["consumption_tax_rate"].sets[0]
    values = found.reference(found.row("STANDARD", "TOTAL")).values
    assert names.reference_text("consumption_tax_rate", values) == "標準税率、合計　10%"
    formula = {"rate": "28/10", "offset": -80_000, "pre_divisor": 4, "pre_unit": 1000}
    assert names.value_text("salary_income", formula) == (
        "（額 ÷ 4、1,000 円未満切捨て）× 280% − 80,000 円"
    )


def test_rounding() -> None:
    assert names.rounding_text("taxable_income_rounding") == "1,000 円未満切捨て"
    assert names.reference_text("taxable_income_rounding", {}) == "1,000 円未満切捨て"
    assert names.rounding_text("used_asset_life") == "1 年未満切捨て"
    assert names.rounding_text("loss_carryover_years") is None
