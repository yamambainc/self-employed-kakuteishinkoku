"""税マスタを引く日付。種類ごとに型を分け、違う種類の日付を渡せなくする。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Self


@dataclass(frozen=True)
class Basis:
    day: date
    name: ClassVar[str]

    @classmethod
    def of(cls, day: date) -> Self:
        return cls(day)


@dataclass(frozen=True)
class TaxYear(Basis):
    """年分。TaxYear(2026) と書く。"""

    name = "TAX_YEAR"

    def __init__(self, year: int) -> None:
        object.__setattr__(self, "day", date(year, 12, 31))

    @classmethod
    def of(cls, day: date) -> Self:
        return cls(day.year)


@dataclass(frozen=True)
class TransactionDate(Basis):
    name = "TRANSACTION_DATE"


@dataclass(frozen=True)
class PaymentDate(Basis):
    name = "PAYMENT_DATE"


@dataclass(frozen=True)
class AcquisitionDate(Basis):
    name = "ACQUISITION_DATE"


BASES: dict[str, type[Basis]] = {
    basis.name: basis for basis in (TaxYear, TransactionDate, PaymentDate, AcquisitionDate)
}
