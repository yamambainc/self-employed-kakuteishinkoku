"""帳票の間で一致しなければならない欄。国税庁の「帳票間項目チェック」のうち、扱う帳票の分。"""

from __future__ import annotations

from collections.abc import Mapping

INCOME_TAX = {
    ("KOA020", "ABB00030"): ("KOA210", "AMF00100"),
    ("KOA020", "ABB00300"): ("KOA210", "AMF00530"),
}

CONSUMPTION_TAX_SPECIAL = {
    ("SHA010", "AAP00000"): ("SHB070", "AYB00080"),
    ("SHA010", "AAQ00040"): ("SHB070", "AYB00020"),
    ("SHA010", "AAQ00050"): ("SHB070", "AYB00030"),
    ("SHA010", "AAQ00060"): ("SHB070", "AYB00040"),
    ("SHA010", "AAS00000"): ("SHB070", "AYB00120"),
    ("SHA010", "AAT00040"): ("SHB070", "AYB00100"),
    ("SHA010", "AAT00050"): ("SHB070", "AYB00110"),
    ("SHA010", "AAJ00030"): ("SHB070", "AYB00160"),
    ("SHA010", "AAJ00050"): ("SHB070", "AYC00040"),
    ("SHA010", "AAU00000"): ("SHB070", "AYB00200"),
    ("SHA010", "AAV00010"): ("SHB070", "AYB00200"),
    ("SHA010", "AAJ00070"): ("SHB070", "AYD00040"),
}

Key = tuple[str, str]


def find_mismatches(amounts: Mapping[Key, int], pairs: Mapping[Key, Key]) -> list[str]:
    """一致しない組を返す。空の欄は 0 とみなす。"""
    return [
        f"{'.'.join(left)} と {'.'.join(right)} が一致しない"
        for left, right in pairs.items()
        if amounts.get(left, 0) != amounts.get(right, 0)
    ]
