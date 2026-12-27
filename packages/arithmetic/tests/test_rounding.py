from fractions import Fraction
from math import ceil, floor

import pytest
from arithmetic import Ratio, Rounding, divide, multiply, round_to_unit, tax_included
from hypothesis import given
from hypothesis import strategies as st

FLOOR, CEIL, HALF_UP = Rounding.FLOOR, Rounding.CEIL, Rounding.HALF_UP


@pytest.mark.parametrize(
    ("n", "d", "floor_", "ceil_", "half_up"),
    [
        (10, 5, 2, 2, 2),
        (11, 5, 2, 3, 2),
        (12, 5, 2, 3, 2),
        (13, 5, 2, 3, 3),
        (5, 2, 2, 3, 3),
        (0, 5, 0, 0, 0),
        (-5, 2, -2, -3, -3),
        (-11, 5, -2, -3, -2),
    ],
)
def test_each_rounding(n: int, d: int, floor_: int, ceil_: int, half_up: int) -> None:
    assert (divide(n, d, FLOOR), divide(n, d, CEIL), divide(n, d, HALF_UP)) == (
        floor_,
        ceil_,
        half_up,
    )


@pytest.mark.parametrize(
    ("amount", "rounding", "unit", "expected"),
    [
        (4_363_636, FLOOR, 1000, 4_363_000),
        (4_363_000, FLOOR, 1000, 4_363_000),
        (999, FLOOR, 1000, 0),
        (68_063, FLOOR, 100, 68_000),
        (-68_063, FLOOR, 100, -68_000),
        (1, CEIL, 100, 100),
        (150, HALF_UP, 100, 200),
        (149, HALF_UP, 100, 100),
    ],
)
def test_unit(amount: int, rounding: Rounding, unit: int, expected: int) -> None:
    assert round_to_unit(amount, rounding, unit) == expected


def test_multiply_rounds_only_once() -> None:
    # 48,600 × 2.1% = 1,020.6
    assert multiply(48_600, Ratio(21, 1000), FLOOR) == 1_020


@pytest.mark.parametrize(
    ("amount", "rate", "expected"),
    [
        (110, Ratio(10, 100), 10),
        (109, Ratio(10, 100), 9),
        (108, Ratio(8, 100), 8),
        (101, Ratio(1, 100), 1),
        (-109, Ratio(10, 100), -9),
    ],
)
def test_tax_included(amount: int, rate: Ratio, expected: int) -> None:
    assert tax_included(amount, rate, FLOOR) == expected


def test_float_is_rejected() -> None:
    with pytest.raises(TypeError):
        divide(1.5, 1, FLOOR)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Ratio(0.1, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize(("num", "den"), [(1, 0), (1, -1), (-1, 1)])
def test_invalid_ratio_is_rejected(num: int, den: int) -> None:
    with pytest.raises(ValueError, match="率"):
        Ratio(num, den)


@given(st.integers(-(10**15), 10**15), st.integers(1, 10**6), st.sampled_from([1, 100, 1000]))
def test_matches_exact_fraction(n: int, d: int, unit: int) -> None:
    exact = Fraction(abs(n), d * unit)
    sign = -1 if n < 0 else 1
    assert divide(n, d, FLOOR, unit) == sign * floor(exact) * unit
    assert divide(n, d, CEIL, unit) == sign * ceil(exact) * unit
    assert divide(n, d, HALF_UP, unit) == sign * floor(exact + Fraction(1, 2)) * unit
