"""GMO あおぞらネット銀行の、デビットカードの利用明細 CSV。

銀行の明細と同じ支払いを表すので、この明細からは仕訳を作らない。
"""

import re
from typing import Final, Literal

from books.adapters.csv_file import Row, header_of, read_rows
from books.adapters.errors import InvalidFile
from books.domain.statement import LineState, Statement, StatementLine

HEADER: Final = (
    "利用日",
    "利用内容",
    "金額",
    "現地通貨(額)",
    "通貨コード",
    "円換算レート",
    "ATM手数料",
    "承認番号",
    "ステータス",
)
STATES: Final[dict[str, LineState]] = {"確定済": "CONFIRMED", "未確定": "PENDING"}


class GmoAozoraDebit:
    NAME = "gmo_aozora_debit_csv"
    LABEL = "GMO あおぞらネット銀行 デビットカードの利用明細"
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
        lines.sort(key=lambda x: x.line_date)
        return Statement(
            format=GmoAozoraDebit.NAME,
            account_identity=None,
            account_label=None,
            period_from=lines[0].line_date,
            period_to=lines[-1].line_date,
            exported_on=lines[-1].line_date,
            opening_amount=None,
            closing_amount=None,
            lines=lines,
            checks=(),
            nature="DETAIL",
        )


def _line(row: Row) -> StatementLine:
    amount = row.number(2, "金額")
    if amount is None and not row.text(2):
        row.fail("金額がありません")
    elif amount == 0:
        row.fail("金額が 0 です")
    approval = row.text(7)
    if not re.fullmatch(r"[0-9A-Za-z]{1,20}", approval):
        row.fail("承認番号が正しくありません")
    state = STATES.get(row.text(8))
    if state is None:
        row.fail("ステータスの値に対応していません")
    currency, foreign = row.text(4), row.text(3)
    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
        row.fail("通貨コードが正しくありません")
    if currency and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", foreign):
        row.fail("現地通貨の額が数字ではありません")
    amount = amount or 0
    return StatementLine(
        row_no=row.no,
        line_date=row.day(0, "利用日"),
        # 負の額は、返金とみなす
        direction="IN" if amount < 0 else "OUT",
        amount=abs(amount),
        kind_code="OTHER",
        raw=tuple(row.values),
        counterparty=row.text(1) or None,
        approval_no=approval,
        original_amount=foreign if currency else None,
        original_currency=currency or None,
        state=state or "CONFIRMED",
    )
