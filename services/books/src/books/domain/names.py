"""明細に現れる名前の正規化。照合だけに使い、元の文字列は変えない。"""

import re
import unicodedata

_SMALL = str.maketrans("ァィゥェォッャュョヮヵヶ", "アイウエオツヤユヨワカケ")
_DASH = re.compile("[-‐-―−ー－─]")
_LEGAL = (
    "株式会社",
    "有限会社",
    "合同会社",
    "合資会社",
    "合名会社",
    "カブシキガイシヤ",
    "ユウゲンガイシヤ",
    "ゴウドウガイシヤ",
)
# 振込の名義に使う略記。前だけ「カ)」、後ろだけ「(カ」、途中は「(カ)」と書く
_ABBREVIATED = re.compile(
    r"(?:^|\()(?:カ|ユ|ド|メ|シ|株|有|同)\)|\((?:カ|ユ|ド|メ|シ|株|有|同)(?:\)|$)"
)
_IGNORED = re.compile(r"[^\wー]|_")


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKC", name).upper().translate(_SMALL)
    text = _DASH.sub("ー", text).strip()
    text = _ABBREVIATED.sub("", text)
    for word in _LEGAL:
        text = text.replace(word, "")
    return _IGNORED.sub("", text)


def normalize_or_none(name: str | None) -> str | None:
    return (normalize(name) or None) if name else None
