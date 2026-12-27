"""GMO あおぞらネット銀行の、全銀協形式の入出金取引明細 CSV。

項目の正本は、銀行の「ファイルフォーマット」の「全銀 CSV」とする。
"""

import csv
import io
import re
from collections.abc import Sequence
from datetime import date
from typing import Final, Literal

from books.adapters.errors import InvalidFile
from books.domain.statement import Direction, KindCode, Statement, StatementLine

BANK_CODE: Final = "0310"
STATEMENT_TYPE: Final = "03"
WIDTHS: Final = {"1": 18, "2": 20, "8": 9, "9": 4}
DIRECTIONS: Final[dict[str, Direction]] = {"1": "IN", "2": "OUT"}
KINDS: Final[dict[str, KindCode]] = {
    "10": "CASH",
    "11": "TRANSFER",
    "14": "DIRECT_DEBIT",
    "18": "OTHER",
    "19": "CORRECTION",
}
SIGNS: Final = {"1": 1, "2": -1}
REIWA_OFFSET: Final = 2018


class _Row:
    """1 行の項目を読み、誤りを集める。"""

    def __init__(self, no: int, values: Sequence[str], errors: list[tuple[int, str]]) -> None:
        self.no = no
        self.values = values
        self._errors = errors

    def fail(self, reason: str) -> None:
        self._errors.append((self.no, reason))

    def text(self, index: int) -> str | None:
        return self.values[index - 1].strip() or None

    def number(self, index: int, name: str) -> int:
        value = self.values[index - 1]
        if re.fullmatch(r"[0-9]+", value):
            return int(value)
        self.fail(f"{name}が数字ではありません")
        return 0

    def day(self, index: int, name: str) -> date:
        value = self.values[index - 1]
        if re.fullmatch(r"[0-9]{6}", value):
            try:
                return date(REIWA_OFFSET + int(value[:2]), int(value[2:4]), int(value[4:]))
            except ValueError:
                pass
        self.fail(f"{name}が日付ではありません")
        return date.min

    def choice[T](self, index: int, name: str, choices: dict[str, T], default: T) -> T:
        value = self.values[index - 1]
        if value in choices:
            return choices[value]
        self.fail(f"{name}の値に対応していません")
        return default


class GmoAozoraZengin:
    NAME = "gmo_aozora_zengin_csv"
    LABEL = "GMO あおぞらネット銀行 全銀協形式"
    HAS_PERIOD = True

    @staticmethod
    def detect(content: bytes) -> Literal["YES", "NO"]:
        try:
            first = next(csv.reader([content[:2000].decode("cp932", "replace").splitlines()[0]]))
        except IndexError, StopIteration, csv.Error:
            return "NO"
        matches = (
            len(first) == WIDTHS["1"]
            and first[0] == "1"
            and first[1] == STATEMENT_TYPE
            and first[6] == BANK_CODE
        )
        return "YES" if matches else "NO"

    @staticmethod
    def parse(content: bytes) -> Statement:
        errors: list[tuple[int, str]] = []
        header, data, trailer, end = _records(content, errors)
        exported_on = header.day(4, "作成日")
        period_from = header.day(5, "期間の始まり")
        period_to = header.day(6, "期間の終わり")
        opening = header.choice(15, "貸越区分", SIGNS, 1) * header.number(17, "取引前残高")
        if period_from > period_to:
            header.fail("期間の始まりが終わりより後です")

        lines = []
        balance = opening
        for row in data:
            line_date = row.day(3, "勘定日")
            if line_date != date.min and not period_from <= line_date <= period_to:
                row.fail("勘定日が対象の期間の外です")
            direction = row.choice(5, "入払区分", DIRECTIONS, "IN")
            amount = row.number(7, "取引金額")
            if amount == 0:
                row.fail("取引金額が 0 です")
            balance += amount if direction == "IN" else -amount
            lines.append(
                StatementLine(
                    row_no=row.no,
                    line_date=line_date,
                    direction=direction,
                    amount=amount,
                    kind_code=row.choice(6, "取引区分", KINDS, "OTHER"),
                    raw=tuple(row.values),
                    balance_amount=balance,
                    counterparty=row.text(15),
                    description=" ".join(t for t in (row.text(18), row.text(19)) if t) or None,
                )
            )
        _verify(lines, balance, trailer, end)
        if errors:
            raise InvalidFile(sorted(errors))
        branch, number = header.values[8], header.values[12].lstrip("0")
        return Statement(
            format=GmoAozoraZengin.NAME,
            account_identity=f"{BANK_CODE}:{branch}:{header.values[11]}:{number}",
            account_label=number[-3:],
            period_from=period_from,
            period_to=period_to,
            exported_on=exported_on,
            opening_amount=opening,
            closing_amount=balance,
            lines=lines,
            checks=("BALANCE", "COUNT", "TOTAL"),
        )


def _records(
    content: bytes, errors: list[tuple[int, str]]
) -> tuple[_Row, Sequence[_Row], _Row, _Row]:
    try:
        text = content.decode("cp932")
    except UnicodeDecodeError as error:
        row_no = content[: error.start].count(b"\n") + 1
        raise InvalidFile([(row_no, "文字コードが cp932 ではありません")]) from None
    if "\n" in text.replace("\r\n", ""):
        raise InvalidFile([(0, "改行が CRLF ではありません")])
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        raise InvalidFile([(0, "CSV として読めません")]) from None

    order = "".join(r[0] if r else "?" for r in rows)
    if not re.fullmatch(r"12*89", order):
        raise InvalidFile([(0, "レコードの並びが、ヘッダ、データ、トレーラ、エンドではありません")])
    wrong = [
        (no, f"項目の数が {WIDTHS[r[0]]} ではありません")
        for no, r in enumerate(rows, 1)
        if len(r) != WIDTHS[r[0]]
    ]
    if wrong:
        raise InvalidFile(wrong)
    records = [_Row(no, r, errors) for no, r in enumerate(rows, 1)]
    return records[0], records[1:-2], records[-2], records[-1]


def _verify(lines: Sequence[StatementLine], balance: int, trailer: _Row, end: _Row) -> None:
    for direction, name, index in (("IN", "入金", 2), ("OUT", "出金", 4)):
        amounts = [x.amount for x in lines if x.direction == direction]
        if trailer.number(index, f"{name}件数") != len(amounts):
            trailer.fail(f"{name}の件数が明細と一致しません")
        if trailer.number(index + 1, f"{name}額合計") != sum(amounts):
            trailer.fail(f"{name}の合計が明細と一致しません")
    closing = trailer.choice(6, "貸越区分", SIGNS, 1) * trailer.number(7, "取引後残高")
    if closing != balance:
        trailer.fail("取引後残高が、取引前残高と明細の合計と一致しません")
    if trailer.number(8, "データの件数") != len(lines):
        trailer.fail("データの件数が明細と一致しません")
    # 銀行が出すファイルでは、ヘッダ、トレーラ、エンドを数えない
    if end.number(2, "レコードの総件数") != len(lines):
        end.fail("レコードの総件数が一致しません")
    if end.number(3, "口座数") != 1:
        end.fail("口座数が 1 ではありません")
