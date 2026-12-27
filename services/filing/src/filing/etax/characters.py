"""使えない文字の検査。スキーマが許す文字にも、e-Taxソフトで組み込めないものがある。"""

from __future__ import annotations

_FORBIDDEN = (
    (0x2460, 0x24FF, "囲み英数字"),
    (0x3200, 0x32FF, "囲み CJK 文字"),
    (0xFF61, 0xFF9F, "半角カナ"),
)


class ForbiddenCharacterError(ValueError):
    def __init__(self, tag: str, char: str, kind: str) -> None:
        super().__init__(f"{tag}: 使えない文字 {char!r}（{kind}）")


def check_text(tag: str, text: str) -> str:
    for char in text:
        for first, last, kind in _FORBIDDEN:
            if first <= ord(char) <= last:
                raise ForbiddenCharacterError(tag, char, kind)
    return text
