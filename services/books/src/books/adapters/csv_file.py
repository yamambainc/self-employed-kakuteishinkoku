"""CSV の形式に共通の読み取り。見出しのある CSV は、HeaderCsv だけで 1 つの形式になる。"""

import csv
import io
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

from books.adapters.adapter import Adapter, Match
from books.adapters.errors import InvalidFile
from books.domain.statement import Check, Direction, Statement, StatementLine

ENCODING = "cp932"


def first_row(content: bytes) -> list[str]:
    """先頭の行。読めなければ空。"""
    try:
        return next(csv.reader([content[:2000].decode(ENCODING, "replace").splitlines()[0]]))
    except IndexError, StopIteration, csv.Error:
        return []


def decode(content: bytes) -> str:
    try:
        return content.decode(ENCODING)
    except UnicodeDecodeError as error:
        row_no = content[: error.start].count(b"\n") + 1
        raise InvalidFile([(row_no, f"文字コードが {ENCODING} ではありません")]) from None


def split_rows(text: str) -> list[list[str]]:
    try:
        return list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        raise InvalidFile([(0, "CSV として読めません")]) from None


def check_widths(rows: Sequence[Sequence[str]], width_of: Callable[[Sequence[str]], int]) -> None:
    """どの行も、項目の数が正しいこと。"""
    wrong = [
        (no, f"項目の数が {width_of(r)} ではありません")
        for no, r in enumerate(rows, 1)
        if len(r) != width_of(r)
    ]
    if wrong:
        raise InvalidFile(wrong)


class Row:
    """1 行の項目を、列の名前で読む。

    読めない値は fail で記録し、仮の値を返して続ける。1 つのファイルの誤りを、まとめて示すため。
    仮の値を使った明細は、parse が InvalidFile を出すので、外に出ない。
    """

    def __init__(
        self,
        no: int,
        values: Sequence[str],
        columns: Mapping[str, int],
        errors: list[tuple[int, str]],
    ) -> None:
        self.no = no
        self.values = values
        self._columns = columns
        self._errors = errors

    def fail(self, reason: str) -> None:
        """この行が読めない理由を記録する。取引の内容（値）は入れない。"""
        self._errors.append((self.no, reason))

    def text(self, name: str) -> str:
        """前後の空白を除いた値。"""
        return self.values[self._columns[name]].strip()

    def number(self, name: str) -> int | None:
        """円の整数。空なら None。"""
        value = self.text(name)
        if not value:
            return None
        if re.fullmatch(r"-?[0-9]{1,13}", value):
            return int(value)
        self.fail(f"{name}が数字ではありません")
        return None

    def required_number(self, name: str) -> int | None:
        """円の整数。空なら誤りにする。誤りのときだけ None を返す。"""
        if not self.text(name):
            self.fail(f"{name}がありません")
        return self.number(name)

    def day(self, name: str) -> date:
        """20260410 の形の日付。"""
        value = self.text(name)
        if re.fullmatch(r"[0-9]{8}", value):
            try:
                return date(int(value[:4]), int(value[4:6]), int(value[6:]))
            except ValueError:
                pass
        self.fail(f"{name}が日付ではありません")
        return date.min

    def choice[T](self, name: str, choices: Mapping[str, T], default: T) -> T:
        """決まった値だけを取る列。default は、読めないときの仮の値。"""
        value = self.text(name)
        if value in choices:
            return choices[value]
        self.fail(f"{name}の値に対応していません")
        return default

    def in_or_out(self, received: str, paid: str) -> tuple[Direction, int]:
        """入金と出金が別の列の金額。どちらか 1 つだけに、正の額が要る。"""
        in_amount, out_amount = self.number(received), self.number(paid)
        amount = in_amount or out_amount or 0
        if (in_amount is None) == (out_amount is None):
            self.fail(f"{received}と{paid}の、どちらか 1 つに金額がありません")
        elif amount <= 0:
            self.fail("金額が 0 以下です")
        return (Direction.OUT if in_amount is None else Direction.IN), amount


@dataclass(frozen=True)
class HeaderCsv(Adapter):
    """1 行目が見出しで、2 行目から後がすべて明細の CSV。"""

    # 見出しの、すべての列。名前と順番が完全に同じファイルだけを、この形式とみなす
    header: Sequence[str]
    read_line: Callable[[Row], StatementLine]
    # すべての行に、取引の後の残高があるか。あれば、残高のつながりも確かめる
    has_balance: bool

    def __post_init__(self) -> None:
        if len(set(self.header)) != len(self.header):
            raise ValueError("見出しに同じ名前の列があり、列の名前では読めません")

    def detect(self, content: bytes) -> Match:
        return Match.YES if first_row(content) == list(self.header) else Match.NO

    def parse(self, content: bytes) -> Statement:
        rows = split_rows(decode(content))
        if not rows or rows[0] != list(self.header):
            raise InvalidFile([(1, "見出しが、この形式と違います")])
        if len(rows) == 1:
            raise InvalidFile([(0, "明細がありません")])
        check_widths(rows, lambda _: len(self.header))
        columns = {name: i for i, name in enumerate(self.header)}
        errors: list[tuple[int, str]] = []
        lines = [self.read_line(Row(no, r, columns, errors)) for no, r in enumerate(rows[1:], 2)]
        if not errors:
            errors += [(x.row_no, "金額が 0 以下です") for x in lines if x.amount <= 0]
        if self.has_balance and not errors:
            errors += [(x.row_no, "残高がありません") for x in lines if x.balance_amount is None]
        if errors:
            raise InvalidFile(sorted(errors))
        return _with_balance(lines) if self.has_balance else _without_balance(lines)


def _with_balance(lines: Sequence[StatementLine]) -> Statement:
    lines = _in_order(lines)
    first, last = lines[0], lines[-1]
    assert first.balance_amount is not None
    return Statement(
        account_identity=None,
        account_label=None,
        period_from=first.line_date,
        period_to=last.line_date,
        # 作成日が無いので、最後の日は途中までの内容とみなす
        exported_on=last.line_date,
        opening_amount=first.balance_amount - first.signed_amount,
        closing_amount=last.balance_amount,
        lines=lines,
        checks=(Check.BALANCE,),
    )


def _without_balance(lines: Sequence[StatementLine]) -> Statement:
    lines = sorted(lines, key=lambda x: x.line_date)
    return Statement(
        account_identity=None,
        account_label=None,
        period_from=lines[0].line_date,
        period_to=lines[-1].line_date,
        exported_on=lines[-1].line_date,
        opening_amount=None,
        closing_amount=None,
        lines=lines,
        checks=(),
    )


def _in_order(lines: Sequence[StatementLine]) -> list[StatementLine]:
    """古い順に並べ、残高のつながりを確かめる。新しい順に並ぶファイルが多いので、先に逆から試す。"""
    oldest_first = list(reversed(lines))
    if not (broken := _breaks(oldest_first)):
        return oldest_first
    if not (broken_as_is := _breaks(lines)):
        return list(lines)
    if lines[0].line_date < lines[-1].line_date:
        broken = broken_as_is
    raise InvalidFile(
        [(no, "前の明細の残高と金額から計算した残高と一致しません") for no in sorted(broken)]
    )


def _breaks(lines: Sequence[StatementLine]) -> list[int]:
    found = []
    for before, line in pairwise(lines):
        assert before.balance_amount is not None
        is_later = line.line_date - before.line_date >= timedelta(0)
        if not is_later or before.balance_amount + line.signed_amount != line.balance_amount:
            found.append(line.row_no)
    return found
