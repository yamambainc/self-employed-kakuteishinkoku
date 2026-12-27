"""帳票の間で一致しなければならない欄。国税庁の「帳票間項目チェック」のうち、扱う帳票の分。"""

from collections.abc import Collection, Mapping

type Key = tuple[str, str]

# 手続の ID ごとの、左右の欄の組
PAIRS: dict[str, dict[Key, tuple[Key, ...]]] = {
    "RKO0010": {
        ("KOA020", "ABB00030"): (("KOA210", "AMF00100"), ("KOA110", "AIG00060")),
        ("KOA020", "ABB00300"): (("KOA210", "AMF00530"), ("KOA110", "AIG00400")),
    }
}


def find_mismatches(
    fields: Mapping[Key, list[str]], forms: Collection[str], pairs: Mapping[Key, tuple[Key, ...]]
) -> list[tuple[Key, Key]]:
    """ファイルに入れた帳票の間で、一致しない組。空の欄は 0 とみなす。"""

    def amount(key: Key) -> int:
        return sum(int(text) for text in fields.get(key, []))

    return [
        (left, right)
        for left, candidates in pairs.items()
        for right in candidates
        if right[0] in forms and amount(left) != amount(right)
    ]
