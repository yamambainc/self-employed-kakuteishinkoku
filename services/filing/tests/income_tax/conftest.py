from collections.abc import Callable

import pytest
from filing.domain.income_tax import IncomeTaxResult, ReturnInput, calculate
from taxrules import RuleBook, read_rules

BOOK = RuleBook(read_rules())


@pytest.fixture
def run() -> Callable[[ReturnInput], IncomeTaxResult]:
    """計算し、検算に問題が無いことも確かめる。"""

    def calculate_and_check(data: ReturnInput) -> IncomeTaxResult:
        result = calculate(data, BOOK)
        assert result.problems == ()
        return result

    return calculate_and_check


@pytest.fixture
def book() -> RuleBook:
    return BOOK
