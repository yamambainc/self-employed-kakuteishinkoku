"""GMO あおぞらネット銀行の、全銀協形式の入出金取引明細 CSV。

項目の正本は、銀行の「ファイルフォーマット」の「全銀 CSV」とする。
https://gmo-aozora.com/support/guide/business-account.pdf

- 見出しは無い。行の先頭の値で、レコードの種類が決まる。

  1 ヘッダ（18 項目）、2 データ（20 項目）、8 トレーラ（9 項目）、9 エンド（4 項目）

- 改行は CRLF とする。
- 日付は、元号の無い和暦 6 桁を、令和として読む。
- 残高は、取引前残高から順に足し引きして求める。貸越区分が 2 の残高は、負の値とする。
- エンドの「レコードの総件数」は、データのレコードだけを数えた値である。
- 照会番号は、期間の中の連番なので使わない。
- 次のどれかが成り立たなければ誤りとする。

  レコードが、ヘッダ 1 件、データ、トレーラ 1 件、エンド 1 件の順に並ぶ
  勘定日が、対象の期間に入る
  入金と出金の件数と合計、データの件数、取引後残高が、明細と一致する
  口座数が 1 である

- 摘要の項目は使われない。振込のほかの明細には、相手の名前も無いことがある。
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

from books.adapters.adapter import Adapter, Match
from books.adapters.csv_file import Row, check_widths, decode, first_row, split_rows
from books.adapters.errors import InvalidFile
from books.domain.statement import Check, Direction, KindCode, Nature, Statement, StatementLine

BANK_CODE: Final = "0310"
STATEMENT_TYPE: Final = "03"
REIWA_OFFSET: Final = 2018

HEADER, DATA, TRAILER, END = "1", "2", "8", "9"
WIDTHS: Final = {HEADER: 18, DATA: 20, TRAILER: 9, END: 4}
# 使う項目の位置。銀行の資料と同じく、1 から数える
ITEMS: Final[Mapping[str, Mapping[str, int]]] = {
    HEADER: {
        "作成日": 4,
        "期間の始まり": 5,
        "期間の終わり": 6,
        "支店コード": 9,
        "科目": 12,
        "口座番号": 13,
        "貸越区分": 15,
        "取引前残高": 17,
    },
    DATA: {
        "勘定日": 3,
        "入払区分": 5,
        "取引区分": 6,
        "取引金額": 7,
        "振込依頼人名": 15,
        "摘要内容": 18,
        "EDI 情報": 19,
    },
    TRAILER: {
        "入金件数": 2,
        "入金額合計": 3,
        "出金件数": 4,
        "出金額合計": 5,
        "貸越区分": 6,
        "取引後残高": 7,
        "データの件数": 8,
    },
    END: {"レコードの総件数": 2, "口座数": 3},
}
DIRECTIONS: Final = {"1": Direction.IN, "2": Direction.OUT}
KINDS: Final = {
    "10": KindCode.CASH,
    "11": KindCode.TRANSFER,
    "14": KindCode.DIRECT_DEBIT,
    "18": KindCode.OTHER,
    "19": KindCode.CORRECTION,
}
SIGNS: Final = {"1": 1, "2": -1}


class _Record(Row):
    """前後の空白を許さず、金額に符号の無いレコード。"""

    def text(self, name: str) -> str:
        return self.values[self._columns[name]]

    def digits(self, name: str) -> int:
        value = self.text(name)
        if re.fullmatch(r"[0-9]+", value):
            return int(value)
        self.fail(f"{name}が数字ではありません")
        return 0

    def day(self, name: str) -> date:
        value = self.text(name)
        if re.fullmatch(r"[0-9]{6}", value):
            try:
                return date(REIWA_OFFSET + int(value[:2]), int(value[2:4]), int(value[4:]))
            except ValueError:
                pass
        self.fail(f"{name}が日付ではありません")
        return date.min


@dataclass(frozen=True)
class _GmoAozoraZengin(Adapter):
    def detect(self, content: bytes) -> Match:
        first = first_row(content)
        matches = (
            len(first) == WIDTHS[HEADER]
            and first[0] == HEADER
            and first[1] == STATEMENT_TYPE
            and first[6] == BANK_CODE
        )
        return Match.YES if matches else Match.NO

    def parse(self, content: bytes) -> Statement:
        errors: list[tuple[int, str]] = []
        header, data, trailer, end = _records(content, errors)
        exported_on = header.day("作成日")
        period_from = header.day("期間の始まり")
        period_to = header.day("期間の終わり")
        sign = header.choice("貸越区分", SIGNS, 1)
        opening = sign * header.digits("取引前残高")
        if period_from > period_to:
            header.fail("期間の始まりが終わりより後です")

        lines = []
        balance = opening
        for row in data:
            line_date = row.day("勘定日")
            if line_date != date.min and not period_from <= line_date <= period_to:
                row.fail("勘定日が対象の期間の外です")
            direction = row.choice("入払区分", DIRECTIONS, Direction.IN)
            amount = row.digits("取引金額")
            if amount == 0:
                row.fail("取引金額が 0 です")
            balance += amount if direction == Direction.IN else -amount
            texts = (row.text("摘要内容").strip(), row.text("EDI 情報").strip())
            lines.append(
                StatementLine(
                    row_no=row.no,
                    line_date=line_date,
                    direction=direction,
                    amount=amount,
                    kind_code=row.choice("取引区分", KINDS, KindCode.OTHER),
                    raw=tuple(row.values),
                    balance_amount=balance,
                    counterparty=row.text("振込依頼人名").strip() or None,
                    description=" ".join(t for t in texts if t) or None,
                )
            )
        _verify(lines, balance, trailer, end)
        if errors:
            raise InvalidFile(sorted(errors))
        number = header.text("口座番号").lstrip("0")
        account = (BANK_CODE, header.text("支店コード"), header.text("科目"), number)
        return Statement(
            account_identity=":".join(account),
            account_label=number[-3:],
            period_from=period_from,
            period_to=period_to,
            exported_on=exported_on,
            opening_amount=opening,
            closing_amount=balance,
            lines=lines,
            checks=(Check.BALANCE, Check.COUNT, Check.TOTAL),
        )


def _records(
    content: bytes, errors: list[tuple[int, str]]
) -> tuple[_Record, Sequence[_Record], _Record, _Record]:
    text = decode(content)
    if "\n" in text.replace("\r\n", ""):
        raise InvalidFile([(0, "改行が CRLF ではありません")])
    rows = split_rows(text)
    order = "".join((r[0] if r else "") or "?" for r in rows)
    if not re.fullmatch(f"{HEADER}{DATA}*{TRAILER}{END}", order):
        raise InvalidFile([(0, "レコードの並びが、ヘッダ、データ、トレーラ、エンドではありません")])
    check_widths(rows, lambda r: WIDTHS[r[0]])
    records = [
        _Record(no, r, {name: at - 1 for name, at in ITEMS[r[0]].items()}, errors)
        for no, r in enumerate(rows, 1)
    ]
    return records[0], records[1:-2], records[-2], records[-1]


def _verify(lines: Sequence[StatementLine], balance: int, trailer: _Record, end: _Record) -> None:
    for direction, name in ((Direction.IN, "入金"), (Direction.OUT, "出金")):
        amounts = [x.amount for x in lines if x.direction == direction]
        if trailer.digits(f"{name}件数") != len(amounts):
            trailer.fail(f"{name}の件数が明細と一致しません")
        if trailer.digits(f"{name}額合計") != sum(amounts):
            trailer.fail(f"{name}の合計が明細と一致しません")
    closing = trailer.choice("貸越区分", SIGNS, 1) * trailer.digits("取引後残高")
    if closing != balance:
        trailer.fail("取引後残高が、取引前残高と明細の合計と一致しません")
    if trailer.digits("データの件数") != len(lines):
        trailer.fail("データの件数が明細と一致しません")
    if end.digits("レコードの総件数") != len(lines):
        end.fail("レコードの総件数が一致しません")
    if end.digits("口座数") != 1:
        end.fail("口座数が 1 ではありません")


ADAPTER = _GmoAozoraZengin(label="GMO あおぞらネット銀行 全銀協形式", nature=Nature.LEDGER)
