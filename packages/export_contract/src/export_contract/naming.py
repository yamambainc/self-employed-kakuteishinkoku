"""ZIP の中のパス。Windows と macOS のどちらでも、そのまま展開できる名前にする。"""

import re
import unicodedata

# Windows で使えない文字を、見た目の近い全角にする
_FORBIDDEN = str.maketrans('\\/:*?"<>|', "＼／：＊？”＜＞｜")
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.IGNORECASE | re.DOTALL)
# 多くのファイルシステムは、1 段を 255 バイトまでとする。番号と拡張子の分を残す
MAX_BYTES = 230
UNNAMED = "名前なし"


def clean(name: str, limit: int = 40) -> str:
    """パスの 1 段に使える名前。"""
    text = unicodedata.normalize("NFC", name).translate(_FORBIDDEN)
    # 制御文字と、文字の向きを変える文字などを除く
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp"))
    # 先頭の点は隠しファイルになり、末尾の点と空白は Windows で消える
    text = text.strip().lstrip(". ")[:limit]
    text = text.encode()[:MAX_BYTES].decode(errors="ignore").rstrip(". ")
    if _RESERVED.fullmatch(text):
        text = f"_{text}"
    return text or UNNAMED


class Paths:
    """1 つのサービスの分のパスを、重ならないように決める。"""

    def __init__(self) -> None:
        self._files: set[str] = set()
        self._directories: dict[str, str] = {}
        self._names: set[str] = set()

    def directory(self, key: str, name: str) -> str:
        """key ごとに 1 つの名前。直した名前が別の key と同じになったら、番号を付ける。"""
        if key not in self._directories:
            self._directories[key] = _unused(self._names, clean(name), "")
        return self._directories[key]

    def file(self, directory: str, stem: str, extension: str) -> str:
        """directory は、直した名前を / でつないだもの。"""
        return _unused(self._files, f"{directory}/{clean(stem, 80)}", extension)


def _unused(used: set[str], name: str, extension: str) -> str:
    number = 1
    while True:
        found = f"{name}{'' if number == 1 else f'_{number}'}{extension}"
        # 大文字と小文字や、正規化だけが違う名前を区別しない環境がある
        key = unicodedata.normalize("NFKC", found).casefold()
        if key not in used:
            used.add(key)
            return found
        number += 1
