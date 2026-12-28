"""取込アダプタが返す、形式によらない明細。"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

# 値は、データベースと API でも同じ文字列を使う


class Direction(StrEnum):
    """お金の向き。"""

    # 入金、返金
    IN = "IN"
    # 出金、利用
    OUT = "OUT"


class LineState(StrEnum):
    CONFIRMED = "CONFIRMED"
    # 後で日付や額が変わり得る利用
    PENDING = "PENDING"


class KindCode(StrEnum):
    """取引区分。"""

    CASH = "CASH"
    TRANSFER = "TRANSFER"
    DIRECT_DEBIT = "DIRECT_DEBIT"
    OTHER = "OTHER"
    CORRECTION = "CORRECTION"


class Nature(StrEnum):
    """明細の性質。"""

    # 科目の残高を動かす明細
    LEDGER = "LEDGER"
    # 別の口座の支払いの内訳を示す明細
    DETAIL = "DETAIL"


class Check(StrEnum):
    """ファイルの中の値と、明細の計算の結果が一致することの検証。"""

    BALANCE = "BALANCE"
    COUNT = "COUNT"
    TOTAL = "TOTAL"


@dataclass(frozen=True)
class StatementLine:
    row_no: int
    line_date: date
    direction: Direction
    amount: int
    kind_code: KindCode
    raw: Sequence[str] = field(repr=False)
    balance_amount: int | None = None
    counterparty: str | None = field(default=None, repr=False)
    description: str | None = field(default=None, repr=False)
    # カードの支払いの承認番号と、端末の番号
    approval_no: str | None = field(default=None, repr=False)
    terminal_id: str | None = field(default=None, repr=False)
    original_amount: str | None = field(default=None, repr=False)
    original_currency: str | None = None
    state: LineState = LineState.CONFIRMED

    @property
    def signed_amount(self) -> int:
        return self.amount if self.direction == Direction.IN else -self.amount


@dataclass(frozen=True)
class Statement:
    # 口座を見分ける値。無い形式では空
    account_identity: str | None = field(repr=False)
    account_label: str | None = field(repr=False)
    period_from: date
    period_to: date
    exported_on: date
    opening_amount: int | None
    closing_amount: int | None
    lines: Sequence[StatementLine]
    # 通った検証の名前
    checks: Sequence[Check]


@dataclass(frozen=True)
class LineKey:
    """同じ取込元の中で、明細を見分ける値。"""

    line_date: date
    identity_key: str
    occurrence_no: int


def line_keys(lines: Sequence[StatementLine]) -> list[LineKey]:
    seen: dict[str, int] = {}
    keys = []
    for line in lines:
        parts = [line.line_date.isoformat(), line.direction, str(line.amount)]
        if line.balance_amount is not None:
            parts.append(str(line.balance_amount))
        else:
            parts += [line.counterparty or "", line.description or ""]
            if line.approval_no:
                parts.append(line.approval_no)
        identity = "|".join(p.replace("|", "||") for p in parts)
        seen[identity] = seen.get(identity, 0) + 1
        keys.append(LineKey(line.line_date, identity, seen[identity]))
    return keys
