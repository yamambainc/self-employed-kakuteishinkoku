"""事業の分と家事の分の分け方。"""

import pytest
from arithmetic import Ratio
from books.domain.apportionment import business_part, business_share


def test_business_part_is_rounded_down() -> None:
    assert business_part(101, Ratio(1, 2)) == 50
    assert business_part(100, Ratio(1, 1)) == 100
    assert business_part(100, Ratio(0, 1)) == 0


@pytest.mark.parametrize(
    ("business", "private", "expected"),
    [
        (158_400, 39_600, 8_000),
        # 万分率の端数は四捨五入する
        (2, 1, 6_667),
        (1, 2, 3_333),
        (1, 19_999, 1),
        (100, 0, None),
        (0, 100, None),
    ],
)
def test_business_share(business: int, private: int, expected: int | None) -> None:
    assert business_share(business, private) == expected
