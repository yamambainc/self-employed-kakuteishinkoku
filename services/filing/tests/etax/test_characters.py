"""e-Tax で使える文字。"""

import pytest
from filing.etax.characters import ForbiddenCharacterError, convert


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ｶｸｳ ﾀﾛｳ", "カクウ タロウ"),
        ("ｶﾞｷﾞ｡", "ガギ。"),
        ("東京都〜千葉県", "東京都～千葉県"),
        ("架空—架空", "架空―架空"),
        ("髙﨑", "髙﨑"),
        ("ガ", "ガ"),
        ("1 行目\n2 行目", "1 行目\n2 行目"),
    ],
)
def test_usable_text_is_kept_or_converted(text: str, expected: str) -> None:
    assert convert(text) == expected


@pytest.mark.parametrize("text", ["①", "㈱", "𠮟", "é", "😀", "\u0007", ""])
def test_other_characters_are_rejected(text: str) -> None:
    with pytest.raises(ForbiddenCharacterError) as error:
        convert(f"架空{text}")
    assert error.value.characters == text


def test_every_wrong_character_is_reported_once() -> None:
    with pytest.raises(ForbiddenCharacterError) as error:
        convert("①②①")
    assert error.value.characters == "①②"
