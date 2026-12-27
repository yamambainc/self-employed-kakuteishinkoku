"""使える文字への変換と検査。

スキーマが許す文字にも、e-Taxソフトで組み込めないものがある。国税庁の「利用可能文字一覧」は、
Windows の日本語の文字（CP932）から半角カナを除いたものと同じ。
"""

import re
import unicodedata

# 同じ形に見えるが、使える文字ではない横線
_DASHES = str.maketrans({"—": "―"})
_HALF_KANA = re.compile("[｡-ﾟ]+")
# 一覧では使えるが、組み込みに失敗することがある
_ENCLOSED = ((0x2460, 0x24FF), (0x3200, 0x32FF))


class ForbiddenCharacterError(ValueError):
    def __init__(self, characters: str) -> None:
        super().__init__("使えない文字")
        self.characters = characters


def normalize(text: str) -> str:
    """半角カナを全角にし、波線などの同じ形の文字を CP932 の側にそろえる。"""
    wide = _HALF_KANA.sub(lambda m: unicodedata.normalize("NFKC", m[0]), text)
    # 結合文字の濁点（macOS のファイル名など）は、1 文字にまとめる
    wide = unicodedata.normalize("NFC", wide) if _has_combining(wide) else wide
    return "".join(_same_shape(c) for c in wide.translate(_DASHES))


def _has_combining(text: str) -> bool:
    return any(c in "゙゚" for c in text)


def _same_shape(char: str) -> str:
    try:
        return char.encode("cp932").decode("cp932")
    except UnicodeEncodeError:
        return char


def convert(text: str) -> str:
    """使える文字だけの文字列にする。直せない文字があれば、すべて示してエラーにする。"""
    found = normalize(text)
    if bad := dict.fromkeys(c for c in found if not _is_usable(c)):
        raise ForbiddenCharacterError("".join(bad))
    return found


def _is_usable(char: str) -> bool:
    if char in "\t\n\r":
        return True
    code = ord(char)
    if code < 0x20 or code == 0x7F or any(first <= code <= last for first, last in _ENCLOSED):
        return False
    try:
        char.encode("cp932")
    except UnicodeEncodeError:
        return False
    # 私用領域の外字
    return not 0xE000 <= code <= 0xF8FF
