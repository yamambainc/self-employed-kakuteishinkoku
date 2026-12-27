"""帳票の間で一致しなければならない欄。国税庁の「帳票間項目チェック」のうち、扱う帳票の分。"""

import re
from collections.abc import Collection, Mapping

type Key = tuple[str, str]
# (左の帳票, 右の帳票) ごとの、左の欄と、右の欄の式。式は、欄の名前を + と - でつなぐ
type Checks = Mapping[tuple[str, str], Mapping[str, str]]

# 付表 6 は、一般用と簡易課税用の申告書で共通
_SPECIAL_BASE = ("AYB00080", "AYB00020", "AYB00030", "AYB00040", "AYB00120", "AYB00100", "AYB00110")
_SPECIAL_REST = ("AYB00160", "AYC00040", "AYB00200", "AYB00200", "AYD00040")

# 手続の ID ごとの組
CHECKS: dict[str, Checks] = {
    "RKO0010": {
        ("KOA020", "KOA210"): {"ABB00030": "AMF00100", "ABB00300": "AMF00530"},
        ("KOA020", "KOA110"): {"ABB00030": "AIG00060", "ABB00300": "AIG00400"},
    },
    "RSH0010": {
        ("SHA010", "SHB017"): {
            "AAP00000": "DSB00030",
            "AAQ00040": "DSC00020",
            "AAQ00050": "DSC00030",
            "AAQ00060": "DSC00040",
            "AAS00000": "DSD00030",
            "AAT00040": "DSD00010",
            "AAT00050": "DSD00020",
            "AAJ00030": "DSE00030",
            "AAJ00050": "DSF00040",
            "AAU00000": "DSF00080",
            "AAV00010": "DSF00130",
            "AAJ00070": "DSF00200",
            "AAJ00080": "DSF00240",
            "AAJ00090": "DSG00000",
            "AAJ00100": "DSH00000",
            "AAK00020": "DSI00010",
            "AAK00030": "DSI00020",
            "AAK00050": "DSJ00010",
            "AAK00060": "DSJ00020",
            # 還付のときは、負の額にする
            "AAW00010": "DSI00020-DSI00010",
            "AAW00040": "DSI00020-DSI00010",
        },
        ("SHA010", "SHB033"): {"AAJ00180": "DTB00070", "AAJ00190": "DTC00030"},
        ("SHA010", "SHB070"): dict(
            zip(
                ("AAP00000", "AAQ00040", "AAQ00050", "AAQ00060", "AAS00000", "AAT00040",
                 "AAT00050", "AAJ00030", "AAJ00050", "AAU00000", "AAV00010", "AAJ00070"),
                (*_SPECIAL_BASE, *_SPECIAL_REST),
                strict=True,
            )
        ),
        ("SHB017", "SHB033"): {
            "DSE00010": "DTI00060+DTJ00010",
            "DSE00020": "DTI00070+DTJ00020",
            "DSF00020": "DTI00020",
            "DSF00030": "DTI00030",
        },
    },
    "RSH0030": {
        ("SHA020", "SHB047"): {
            "ABO00000": "DUB00030",
            "ABP00040": "DUC00010",
            "ABP00050": "DUC00020",
            "ABP00060": "DUC00030",
            "ABR00000": "DUD00030",
            "ABS00040": "DUD00010",
            "ABS00050": "DUD00020",
            "ABI00030": "DUE00030",
            "ABI00050": "DUF00040",
            "ABT00000": "DUF00080",
            "ABI00070": "DUF00120",
            "ABI00080": "DUF00160",
            "ABI00090": "DUG00000",
            "ABI00100": "DUH00000",
            "ABJ00020": "DUI00010",
            "ABJ00030": "DUI00020",
            "ABJ00050": "DUJ00010",
            "ABJ00060": "DUJ00020",
            "ABV00010": "DUI00020-DUI00010",
            "ABV00040": "DUI00020-DUI00010",
        },
        ("SHA020", "SHB070"): dict(
            zip(
                ("ABO00000", "ABP00040", "ABP00050", "ABP00060", "ABR00000", "ABS00040",
                 "ABS00050", "ABI00030", "ABI00050", "ABT00000", "ABU00010", "ABI00070"),
                (*_SPECIAL_BASE, *_SPECIAL_REST),
                strict=True,
            )
        ),
        ("SHB067", "SHB047"): {
            "DVB00020": "DUD00010",
            "DVB00030": "DUD00020",
            "DVB00040": "DUD00030",
            "DVB00060": "DUE00010",
            "DVB00070": "DUE00020",
            "DVB00080": "DUE00030",
            "DVB00100": "DUF00060",
            "DVB00110": "DUF00070",
            "DVB00120": "DUF00080",
        },
        # 1 種類の事業だけなら前の欄、ほかは後の欄に書く。どちらか一方だけに値がある
        ("SHB047", "SHB067"): {
            "DUF00020": "DVC00020+DVE00730",
            "DUF00030": "DVC00030+DVE00740",
            "DUF00040": "DVC00040+DVE00750",
        },
    },
}  # fmt: skip

_TERM = re.compile(r"([+-]?)(\w+)")


def find_mismatches(
    fields: Mapping[Key, list[str]], forms: Collection[str], checks: Checks
) -> list[tuple[Key, Key]]:
    """ファイルに入れた帳票の間で、一致しない組。空の欄は 0 とみなす。"""

    def amount(form: str, expression: str) -> int:
        return sum(
            (-1 if sign == "-" else 1) * int(text)
            for sign, tag in _TERM.findall(expression)
            for text in fields.get((form, tag), [])
        )

    return [
        ((left, tag), (right, _TERM.findall(expression)[0][1]))
        for (left, right), pairs in checks.items()
        if left in forms and right in forms
        for tag, expression in pairs.items()
        if amount(left, tag) != amount(right, expression)
    ]
