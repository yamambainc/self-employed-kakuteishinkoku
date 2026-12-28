import unicodedata

import pytest
from export_contract import Paths, clean


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("架空/商店: 本店?", "架空／商店： 本店？"),
        ("..", "名前なし"),
        ("  ", "名前なし"),
        ("../../etc", "／..／etc"),
        ("架空商店. . ", "架空商店"),
        ("CON", "_CON"),
        ("nul.txt", "_nul.txt"),
        ("console", "console"),
        ("架空‮\n​商店", "架空商店"),
        (unicodedata.normalize("NFD", "ガス"), "ガス"),
        ("あ" * 39 + ". い", "あ" * 39),
    ],
)
def test_name_can_be_used_as_a_path(name: str, expected: str) -> None:
    assert clean(name) == expected


def test_long_name_fits_in_bytes() -> None:
    paths = Paths()
    for _ in range(12):
        name = paths.file("other", "😀" * 80, ".heic").removeprefix("other/")
        assert len(name.encode()) <= 255


def test_same_paths_are_numbered() -> None:
    paths = Paths()
    found = [paths.file("receipt", s, ".pdf") for s in ("A", "a", "Ａ", "A_2", "b")]
    assert found == [
        "receipt/A.pdf",
        "receipt/a_2.pdf",
        "receipt/Ａ_3.pdf",
        "receipt/A_2_2.pdf",
        "receipt/b.pdf",
    ]


def test_directories_are_kept_by_key() -> None:
    paths = Paths()
    long = "あ" * 50
    assert paths.directory("1", long) == "あ" * 40
    assert paths.directory("2", long + "い") == "あ" * 40 + "_2"
    assert paths.directory("1", long) == "あ" * 40
