"""GMO あおぞらネット銀行の、入出金明細の通常の CSV。

- 新しい明細から順に並ぶ。
- 口座番号と対象の期間は入っていない。
- 摘要から、次の項目を取り出す。

  Visaデビット利用、Visaデビット取消 で始まる: 相手（店名）、承認番号、端末の番号（TID）。決まり文句は摘要に残す
  振込 と名前: 取引区分を振込とし、相手に名前を入れる
  ほか: 全文を摘要に入れる

- 取引区分は、全銀協形式の同じ明細と同じ値にする。どちらを先に取り込んでも、同じ明細にするため。
"""

import re
from typing import Final, NamedTuple

from books.adapters.csv_file import HeaderCsv, Row
from books.domain.statement import KindCode, Nature, StatementLine

# 「Visaデビット利用　海外 店名 承認番号：6 桁 TID：端末の番号」の形
_CARD: Final = re.compile(
    r"(?P<title>Visaデビット(?:利用|取消)(?:　海外(?:（差額分）)?)?)[ 　]+(?P<shop>.+?)"
    r"[ 　]+承認番号：(?P<approval>[0-9]{6})(?:[ 　]+TID：(?P<terminal>[0-9A-Za-z]+))?"
)
_TRANSFER: Final = re.compile(r"振込[ 　]+(?P<name>.+)")


class _Summary(NamedTuple):
    """摘要から取り出した項目。"""

    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None = None
    terminal_id: str | None = None


def _read_summary(text: str) -> _Summary:
    if card := _CARD.fullmatch(text):
        return _Summary(
            KindCode.OTHER, card["shop"].strip(), card["title"], card["approval"], card["terminal"]
        )
    if transfer := _TRANSFER.fullmatch(text):
        return _Summary(KindCode.TRANSFER, transfer["name"].strip(), None)
    return _Summary(KindCode.TRANSFER if text == "振込" else KindCode.OTHER, None, text or None)


def _read_line(row: Row) -> StatementLine:
    direction, amount = row.in_or_out(received="入金金額", paid="出金金額")
    summary = _read_summary(row.text("摘要"))
    return StatementLine(
        row_no=row.no,
        line_date=row.day("日付"),
        direction=direction,
        amount=amount,
        kind_code=summary.kind_code,
        raw=tuple(row.values),
        balance_amount=row.required_number("残高"),
        counterparty=summary.counterparty,
        description=summary.description,
        approval_no=summary.approval_no,
        terminal_id=summary.terminal_id,
    )


ADAPTER = HeaderCsv(
    label="GMO あおぞらネット銀行 入出金明細（通常の CSV）",
    nature=Nature.LEDGER,
    header=("日付", "摘要", "入金金額", "出金金額", "残高", "メモ"),
    has_balance=True,
    read_line=_read_line,
)
