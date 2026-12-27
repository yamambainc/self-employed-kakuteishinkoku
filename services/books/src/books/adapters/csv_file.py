"""見出しの付いた CSV を読む。どの形式のアダプタも使う。"""

import csv
import io
import re
from collections.abc import Sequence
from datetime import date

from books.adapters.errors import InvalidFile


def header_of(content: bytes) -> list[str]:
    """先頭の行。読めなければ空。"""
    try:
        return next(csv.reader([content[:2000].decode("cp932", "replace").splitlines()[0]]))
    except IndexError, StopIteration, csv.Error:
        return []


class Row:
    """1 行の項目を読み、誤りを集める。"""

    def __init__(self, no: int, values: Sequence[str], errors: list[tuple[int, str]]) -> None:
        self.no = no
        self.values = values
        self._errors = errors

    def fail(self, reason: str) -> None:
        self._errors.append((self.no, reason))

    def text(self, index: int) -> str:
        return self.values[index].strip()

    def number(self, index: int, name: str) -> int | None:
        """円の整数。空なら None。"""
        value = self.text(index)
        if not value:
            return None
        if re.fullmatch(r"-?[0-9]{1,13}", value):
            return int(value)
        self.fail(f"{name}が数字ではありません")
        return None

    def day(self, index: int, name: str) -> date:
        value = self.text(index)
        if re.fullmatch(r"[0-9]{8}", value):
            try:
                return date(int(value[:4]), int(value[4:6]), int(value[6:]))
            except ValueError:
                pass
        self.fail(f"{name}が日付ではありません")
        return date.min


def read_rows(content: bytes, header: Sequence[str], errors: list[tuple[int, str]]) -> list[Row]:
    """見出しを確かめて、データの行を返す。"""
    try:
        text = content.decode("cp932")
    except UnicodeDecodeError as error:
        row_no = content[: error.start].count(b"\n") + 1
        raise InvalidFile([(row_no, "文字コードが cp932 ではありません")]) from None
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        raise InvalidFile([(0, "CSV として読めません")]) from None
    if not rows or rows[0] != list(header):
        raise InvalidFile([(1, "見出しが、この形式と違います")])
    if len(rows) == 1:
        raise InvalidFile([(0, "明細がありません")])
    wrong = [
        (no, f"項目の数が {len(header)} ではありません")
        for no, r in enumerate(rows, 1)
        if len(r) != len(header)
    ]
    if wrong:
        raise InvalidFile(wrong)
    return [Row(no, r, errors) for no, r in enumerate(rows[1:], 2)]
