"""見つけた誤りと、計算を止める例外。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    """見つけたこと。code は画面で直す場所を示すために使う。"""

    code: str
    message: str
    index: int | None = None
    """同じ種類の入力が複数あるときの、何番目か。0 から数える。"""


class InputError(ValueError):
    """入力が足りないか、食い違っている。見つけた誤りをすべて持つ。"""

    def __init__(self, findings: Iterable[Finding]) -> None:
        self.findings = tuple(findings)
        super().__init__("、".join(f.message for f in self.findings))


class UnsupportedError(Exception):
    """対応していない条件。0 円として進めずに計算を止める。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
