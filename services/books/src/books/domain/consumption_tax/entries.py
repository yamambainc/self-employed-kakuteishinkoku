"""税抜経理の消費税の行と、精算の仕訳。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from arithmetic import Rounding, divide
from taxrules import TransactionDate, codes

from books.domain.consumption_tax.lines import rate_on
from books.domain.consumption_tax.model import InvoiceStatus, RateKind, Rules, Totals

type Role = Literal[
    "TAX_EXPENSE",
    "TAX_PAYABLE",
    "TAX_RECEIVABLE",
    "OUTPUT_TAX",
    "INPUT_TAX",
    "INTERIM_TAX_ASSET",
    "OTHER_INCOME",
    "OTHER_EXPENSE",
]


@dataclass(frozen=True)
class SplitLine:
    """本体と、仮受消費税または仮払消費税の額。"""

    net: int
    tax: int


def split_line(
    gross: int,
    rate_kind: RateKind,
    tax_date: date,
    rules: Rules,
    *,
    invoice_status: InvoiceStatus | None = None,
    stated_tax: int | None = None,
) -> SplitLine:
    """税込の額を分ける。invoice_status は仕入の行だけに渡す。

    stated_tax は、請求書に書かれた消費税額。無ければ、税込の額から計算する。
    """
    rate = rate_on(rules, tax_date, rate_kind)
    tax = stated_tax
    if tax is None:
        tax = divide(gross * rate.total, rate.gross, Rounding.FLOOR)
    if invoice_status == "NONE":
        tax = 0
    elif invoice_status == "TRANSITIONAL":
        found = rules.find(codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(tax_date))
        ratio = found.ratio()
        if stated_tax is None:
            tax = found.round(gross * rate.total * ratio.num, rate.gross * ratio.den)
        else:
            tax = found.round(tax * ratio.num, ratio.den)
    return SplitLine(gross - tax, tax)


@dataclass(frozen=True)
class SettlementLine:
    side: Literal["DEBIT", "CREDIT"]
    role: Role
    amount: int


def settlement_entry(
    totals: Totals,
    *,
    tax_excluded: bool,
    interim_paid: int = 0,
    output_tax: int = 0,
    input_tax: int = 0,
) -> tuple[SettlementLine, ...]:
    """精算の仕訳の行。

    interim_paid は、帳簿の中間納付の額（実際に払った額）とする。申告書の額を使わないのは、
    年末までに払っていない分も、未払消費税として残すため。
    output_tax は仮受消費税の貸方の残高、input_tax は仮払消費税の借方の残高。
    """
    rest = totals.annual - interim_paid
    # 借方を正とする
    signed: list[tuple[Role, int]]
    if tax_excluded:
        signed = [
            ("OUTPUT_TAX", output_tax),
            ("INPUT_TAX", -input_tax),
            ("INTERIM_TAX_ASSET", -interim_paid),
            _rest(rest),
        ]
        difference = -sum(amount for _, amount in signed)
        signed.append(("OTHER_EXPENSE" if difference > 0 else "OTHER_INCOME", difference))
    else:
        signed = [("TAX_EXPENSE" if rest > 0 else "OTHER_INCOME", rest), _rest(rest)]
    lines = [
        SettlementLine("DEBIT" if amount > 0 else "CREDIT", role, abs(amount))
        for role, amount in signed
        if amount
    ]
    return tuple(sorted(lines, key=lambda line: line.side == "CREDIT"))


def _rest(rest: int) -> tuple[Role, int]:
    """残りは未払消費税、還付なら未収入金とする。"""
    return ("TAX_PAYABLE" if rest > 0 else "TAX_RECEIVABLE", -rest)
