"""定義の誤りが、読むときに止まることを確かめる。"""

from __future__ import annotations

import pytest
from arithmetic import Ratio
from taxrules import RuleDefinitionError, RuleRow, RuleRowMissingError
from taxrules.source import parse_rule

VALID = """\
code: demo
name: 見本
date_basis: TAX_YEAR
rounding: FLOOR
rounding_unit: 1
sets:
  - valid_from: 2025-01-01
    valid_to: 2025-12-31
    source: {title: 見本, url: https://example.com/}
    rows:
      - {below: 101, rate: 1/2, offset: 10}
      - {from: 101, amount: 60}
  - valid_from: 2026-01-01
    valid_to: OPEN
    source: {title: 見本, url: https://example.com/}
    rows:
      - {rate: 28/10, offset: -80000, pre_divisor: 4, pre_unit: 1000}
"""


def test_valid_definition() -> None:
    rule = parse_rule(VALID)
    first, second = rule.sets
    assert [first.calculate(base) for base in (0, 99, 100, 101)] == [10, 59, 60, 60]
    # 2,203,999 ÷ 4 を千円未満切捨て → 550,000 × 2.8 − 80,000
    assert second.calculate(2_203_999) == 1_460_000
    assert second.valid_to.isoformat() == "9999-12-31"
    assert first.reference(first.at(100)).values == {
        "offset": 10,
        "lower": 0,
        "upper": 101,
        "rate": "1/2",
    }


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("from: 101", "from: 102", "すき間か重なり"),
        ("from: 101", "from: 100", "すき間か重なり"),
        ("{below: 101, rate", "{from: 1, below: 101, rate", "0 円から上限なし"),
        ("{from: 101, amount", "{from: 101, below: 200, amount", "0 円から上限なし"),
        ("valid_from: 2026-01-01", "valid_from: 2025-01-01", "重なる"),
        ("valid_from: 2026-01-01", "valid_from: 2026-04-01", "1 月 1 日"),
        ("valid_to: 2025-12-31", "valid_to: 2024-12-31", "終わりより後"),
        ("valid_to: 2025-12-31", "valid_to:", "日付で書く"),
        ("TAX_YEAR", "YEAR", "date_basis"),
        ("rounding: FLOOR", "rounding: DOWN", "DOWN"),
        ("rounding_unit: 1\n", "", "両方書く"),
        ("rate: 1/2", "rate: 0.5", "分子/分母"),
        ("rate: 1/2", "rate: 1/0", "分子/分母"),
        ("amount: 60", "amount: 60.0", "整数"),
        ("amount: 60", "amount: 60, rate: 1/2", "両方がある"),
        ("amount: 60", "amount: 60, offset: 1", "率の無い行"),
        ("amount: 60", "amuont: 60", "知らない項目"),
        ("offset: 10", "offset: 10, offset: 20", "2 つある"),
        (", pre_unit: 1000", "", "両方書く"),
        ("url: https://example.com/", 'url: ""', "url"),
        ("name: 見本\n", "", "足りない"),
    ],
)
def test_mistakes_are_rejected(before: str, after: str, message: str) -> None:
    assert before in VALID
    with pytest.raises(RuleDefinitionError, match=message):
        parse_rule(VALID.replace(before, after, 1))


def test_calculation_without_rounding_is_rejected() -> None:
    rule = parse_rule(VALID.replace("rounding: FLOOR\nrounding_unit: 1\n", ""))
    with pytest.raises(RuleDefinitionError, match="端数処理"):
        rule.sets[0].calculate(50)


def test_unknown_key_is_rejected() -> None:
    rule_set = parse_rule(VALID).sets[1]
    with pytest.raises(RuleRowMissingError):
        rule_set.ratio("TYPO")
    with pytest.raises(RuleRowMissingError):
        parse_rule(VALID).sets[0].amount()
    with pytest.raises(RuleRowMissingError):
        RuleRow(ratio=Ratio(1, 2)).require_amount()
