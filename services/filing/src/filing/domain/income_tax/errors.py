from __future__ import annotations


class InputError(ValueError):
    """入力が足りないか、食い違っている。code は画面で直す場所を示すために使う。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class UnsupportedError(Exception):
    """対応していない条件。0 円として進めずに計算を止める。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
