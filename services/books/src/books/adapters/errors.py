"""読めないファイルの誤り。"""

from collections.abc import Sequence


class InvalidFile(Exception):
    """行の番号と理由の一覧を持つ。0 行目はファイルの全体を指す。"""

    def __init__(self, errors: Sequence[tuple[int, str]]) -> None:
        super().__init__(f"{len(errors)} errors")
        self.errors = list(errors)
