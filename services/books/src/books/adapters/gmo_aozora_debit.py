"""GMO あおぞらネット銀行の、デビットカードの利用明細 CSV。

- 銀行の入出金明細と同じ支払いを表すので、性質は DETAIL とし、この明細からは仕訳を作らない。
- 残高は無い。
- 負の金額は返金とみなす。
- 通貨コードがある行は、現地通貨の額と通貨を持つ。
"""

import re

from books.adapters.csv_file import HeaderCsv, Row
from books.domain.statement import Direction, KindCode, LineState, Nature, StatementLine


def _read_line(row: Row) -> StatementLine:
    amount = row.required_number("金額")
    if amount == 0:
        row.fail("金額が 0 です")
    amount = amount or 0
    approval = row.text("承認番号")
    if not re.fullmatch(r"[0-9A-Za-z]{1,20}", approval):
        row.fail("承認番号が正しくありません")
    currency, foreign = row.text("通貨コード"), row.text("現地通貨(額)")
    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
        row.fail("通貨コードが正しくありません")
    if currency and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", foreign):
        row.fail("現地通貨の額が数字ではありません")
    return StatementLine(
        row_no=row.no,
        line_date=row.day("利用日"),
        direction=Direction.IN if amount < 0 else Direction.OUT,
        amount=abs(amount),
        kind_code=KindCode.OTHER,
        raw=tuple(row.values),
        counterparty=row.text("利用内容") or None,
        approval_no=approval,
        original_amount=foreign if currency else None,
        original_currency=currency or None,
        state=row.choice(
            "ステータス",
            {"確定済": LineState.CONFIRMED, "未確定": LineState.PENDING},
            LineState.CONFIRMED,
        ),
    )


ADAPTER = HeaderCsv(
    label="GMO あおぞらネット銀行 デビットカードの利用明細",
    nature=Nature.DETAIL,
    header=(
        "利用日",
        "利用内容",
        "金額",
        "現地通貨(額)",
        "通貨コード",
        "円換算レート",
        "ATM手数料",
        "承認番号",
        "ステータス",
    ),
    has_balance=False,
    read_line=_read_line,
)
