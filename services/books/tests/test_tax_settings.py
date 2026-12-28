"""納税義務の判定に合う設定と、合わない設定。境界額の出典は docs/tax/consumption-tax に書く。"""

from datetime import date
from typing import Any

import pytest
from books.domain.consumption_tax import (
    LiabilityInput,
    MethodSetting,
    SettingProblem,
    find_setting_problems,
    is_registered_in,
    judge_liability,
    recommend,
)
from taxrules import RuleBook, read_rules

BOOK = RuleBook(read_rules())
# 免税でよい人
LOW: dict[str, Any] = {"base_period_sales": 0, "specified_period_sales": 0}


def person(**changes: Any) -> LiabilityInput:
    values: dict[str, Any] = {
        "year": 2026,
        "is_registered": False,
        "has_elected": False,
        "base_period_sales": None,
        "specified_period_sales": None,
    }
    return LiabilityInput(**(values | changes))


@pytest.mark.parametrize(
    ("registered_on", "expected"),
    [(None, True), (date(2026, 12, 31), True), (date(2027, 1, 1), False)],
)
def test_registration_counts_from_its_year(registered_on: date | None, expected: bool) -> None:
    assert is_registered_in(2026, registered_on) == expected


@pytest.mark.parametrize(
    ("changes", "registered_on", "has_notice", "method", "taxable_from", "special"),
    [
        (LOW, None, False, "EXEMPT", None, (None, False)),
        # 売上が分からなければ、免税とは言えない
        ({}, None, False, None, None, (None, False)),
        # 登録だけで課税事業者になる年は、登録日から
        (LOW | {"is_registered": True}, date(2026, 4, 1), False, "STANDARD", date(2026, 4, 1),
         ("TWENTY_PERCENT", True)),
        # 前の年に登録していれば、年の初めから
        (LOW | {"is_registered": True}, date(2025, 4, 1), False, "STANDARD", date(2026, 1, 1),
         ("TWENTY_PERCENT", True)),
        # 登録していて過去の売上が分からなければ、特例は示すが、使えるかは決めない
        ({"is_registered": True}, date(2026, 4, 1), False, "STANDARD", date(2026, 4, 1),
         ("TWENTY_PERCENT", None)),
        # 売上でも課税事業者になる年は、年の初めからで、特例は使えない
        ({"base_period_sales": 10_000_001, "is_registered": True}, date(2026, 4, 1), False,
         "STANDARD", date(2026, 1, 1), (None, False)),
        # 届出があって売上が分からないときは、届出のとおりとする
        ({"has_elected": True}, None, True, "SIMPLIFIED", date(2026, 1, 1), (None, False)),
        ({"base_period_sales": 50_000_000}, None, True, "SIMPLIFIED", date(2026, 1, 1),
         (None, False)),
        ({"base_period_sales": 50_000_001}, None, True, "STANDARD", date(2026, 1, 1),
         (None, False)),
    ],
)  # fmt: skip
def test_recommended_settings(
    changes: dict[str, Any],
    registered_on: date | None,
    has_notice: bool,
    method: MethodSetting | None,
    taxable_from: date | None,
    special: tuple[str | None, bool | None],
) -> None:
    found = recommend(
        person(**changes), BOOK, registered_on=registered_on, has_simplified_notice=has_notice
    )
    assert (found.method, found.taxable_from) == (method, taxable_from)
    assert (found.special_code, found.is_special_available) == special


def problems(
    data: LiabilityInput, method: MethodSetting, *, uses_special: bool = False
) -> tuple[SettingProblem, ...]:
    return find_setting_problems(
        data, judge_liability(data, BOOK), BOOK, method=method, uses_special=uses_special
    )


def test_settings_that_do_not_fit() -> None:
    large = person(base_period_sales=50_000_001)
    assert problems(large, "EXEMPT") == (SettingProblem.TAXABLE_BUT_EXEMPT,)
    assert problems(large, "STANDARD") == ()
    assert problems(large, "SIMPLIFIED") == (SettingProblem.SIMPLIFIED_NOT_AVAILABLE,)
    assert problems(large, "STANDARD", uses_special=True) == (SettingProblem.SPECIAL_NOT_AVAILABLE,)
    small = person(**LOW)
    assert problems(small, "EXEMPT") == ()
    assert problems(small, "STANDARD") == (SettingProblem.EXEMPT_BUT_TAXABLE,)


def test_unknown_sales_are_not_a_problem() -> None:
    unknown = person()
    assert problems(unknown, "EXEMPT") == problems(unknown, "SIMPLIFIED") == ()
    registered = person(is_registered=True)
    assert problems(registered, "STANDARD", uses_special=True) == ()
