"""手取りの額から、請求の額を求める。税額は、国税庁の報酬の源泉徴収の表で確かめる。"""

from datetime import date

import pytest
from arithmetic import Ratio
from books.domain.withholding import UNIT, Billed, find_bill
from hypothesis import given
from hypothesis import strategies as st
from taxrules import PaymentDate, RuleBook, codes, read_rules

RULE = RuleBook(read_rules()).find(codes.WITHHOLDING_TAX, PaymentDate(date(2026, 5, 1)))
RATE = Ratio(10, 100)


@pytest.mark.parametrize(
    ("received", "total", "withheld"),
    [
        # 報酬 100,000 円と消費税 10,000 円。税抜の額から 10.21%
        (99_790, 110_000, 10_210),
        # 消費税を分けていない請求書では、税込の額から 10.21%
        (98_769, 110_000, 11_231),
        # 免税事業者で、消費税を請求しない
        (89_790, 100_000, 10_210),
        # 100 万円を超える分は 20.42%。102,100 + 200,000 × 20.42%
        (1_177_060, 1_320_000, 142_940),
        # ちょうど 100 万円
        (997_900, 1_100_000, 102_100),
    ],
)
def test_bill_is_found(received: int, total: int, withheld: int) -> None:
    assert find_bill(received, RATE, RULE) == Billed(total, withheld)


@pytest.mark.parametrize("received", [1, 99_789, 99_791, 110_000, 1_000_000])
def test_amount_without_withholding_is_not_a_bill(received: int) -> None:
    assert find_bill(received, RATE, RULE) is None


@given(st.integers(1, 30_000))
def test_every_round_fee_is_found(thousands: int) -> None:
    fee = thousands * UNIT
    withheld = RULE.calculate(fee)
    assert find_bill(fee + fee // 10 - withheld, RATE, RULE) == Billed(fee + fee // 10, withheld)
