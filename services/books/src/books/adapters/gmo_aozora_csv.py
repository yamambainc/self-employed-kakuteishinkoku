"""GMO あおぞらネット銀行の、入出金明細の通常の CSV。

口座番号と対象の期間は入っていない。残高のつながりで、行の抜けや順番の誤りを見つける。
"""

import re
from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise
from typing import Final, Literal, NamedTuple

from books.adapters.csv_file import Row, header_of, read_rows
from books.adapters.errors import InvalidFile
from books.domain.statement import KindCode, Statement, StatementLine

HEADER: Final = ("日付", "摘要", "入金金額", "出金金額", "残高", "メモ")
# 「Visaデビット利用　海外 店名 承認番号：6 桁 TID：端末の番号」の形
_CARD = re.compile(
    r"(?P<title>Visaデビット(?:利用|取消)(?:　海外(?:（差額分）)?)?)[ 　]+(?P<shop>.+?)"
    r"[ 　]+承認番号：(?P<approval>[0-9]{6})(?:[ 　]+TID：(?P<terminal>[0-9A-Za-z]+))?"
)
_TRANSFER = re.compile(r"振込[ 　]+(?P<name>.+)")


class _Summary(NamedTuple):
    """摘要から取り出した項目。"""

    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None = None
    terminal_id: str | None = None


def _read_summary(text: str) -> _Summary:
    # 取引区分は、全銀協形式の同じ明細と同じ値にする
    if card := _CARD.fullmatch(text):
        return _Summary(
            "OTHER", card["shop"].strip(), card["title"], card["approval"], card["terminal"]
        )
    if transfer := _TRANSFER.fullmatch(text):
        return _Summary("TRANSFER", transfer["name"].strip(), None)
    return _Summary("TRANSFER" if text == "振込" else "OTHER", None, text or None)


class GmoAozoraCsv:
    NAME = "gmo_aozora_csv"
    LABEL = "GMO あおぞらネット銀行 入出金明細（通常の CSV）"
    HAS_PERIOD = False

    @staticmethod
    def detect(content: bytes) -> Literal["YES", "NO"]:
        return "YES" if header_of(content) == list(HEADER) else "NO"

    @staticmethod
    def parse(content: bytes) -> Statement:
        errors: list[tuple[int, str]] = []
        lines = [_line(row) for row in read_rows(content, HEADER, errors)]
        if errors:
            raise InvalidFile(sorted(errors))
        lines = _in_order(lines)
        first, last = lines[0], lines[-1]
        assert first.balance_amount is not None
        return Statement(
            format=GmoAozoraCsv.NAME,
            account_identity=None,
            account_label=None,
            period_from=first.line_date,
            period_to=last.line_date,
            # 作成日が無いので、最後の日は途中までの内容とみなす
            exported_on=last.line_date,
            opening_amount=first.balance_amount - first.signed_amount,
            closing_amount=last.balance_amount,
            lines=lines,
            checks=("BALANCE",),
        )


def _line(row: Row) -> StatementLine:
    received, paid = row.number(2, "入金金額"), row.number(3, "出金金額")
    amount = received or paid or 0
    if (received is None) == (paid is None):
        row.fail("入金金額と出金金額の、どちらか 1 つに金額がありません")
    elif amount <= 0:
        row.fail("金額が 0 以下です")
    balance = row.number(4, "残高")
    if balance is None and not row.text(4):
        row.fail("残高がありません")
    summary = _read_summary(row.text(1))
    return StatementLine(
        row_no=row.no,
        line_date=row.day(0, "日付"),
        direction="OUT" if received is None else "IN",
        amount=amount,
        kind_code=summary.kind_code,
        raw=tuple(row.values),
        balance_amount=balance,
        counterparty=summary.counterparty,
        description=summary.description,
        approval_no=summary.approval_no,
        terminal_id=summary.terminal_id,
    )


def _in_order(lines: Sequence[StatementLine]) -> list[StatementLine]:
    """古い順に並べ、残高のつながりを確かめる。銀行のファイルは新しい順に並ぶ。"""
    oldest_first = list(reversed(lines))
    broken = _breaks(oldest_first)
    if broken and not _breaks(lines):
        return list(lines)
    if broken:
        raise InvalidFile(
            [(no, "前の明細の残高と金額から計算した残高と一致しません") for no in sorted(broken)]
        )
    return oldest_first


def _breaks(lines: Sequence[StatementLine]) -> list[int]:
    found = []
    for before, line in pairwise(lines):
        assert before.balance_amount is not None
        is_later = line.line_date - before.line_date >= timedelta(0)
        if not is_later or before.balance_amount + line.signed_amount != line.balance_amount:
            found.append(line.row_no)
    return found
