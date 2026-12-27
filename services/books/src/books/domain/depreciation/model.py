"""入力と結果の型。列の意味は docs/design/books/data-model/fixed-assets.md に書く。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Protocol

from arithmetic import Ratio, Step
from taxrules import Basis, RuleCode, RuleSet


class DepreciationInputError(ValueError):
    """入力が足りないか、食い違っている。code は画面で直す場所を示すために使う。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Rules(Protocol):
    """税マスタを引く処理。taxrules.RuleBook が当てはまる。"""

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet: ...

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None: ...


class AssetClass(StrEnum):
    BUILDING = "BUILDING"
    BUILDING_FIXTURES = "BUILDING_FIXTURES"
    STRUCTURE = "STRUCTURE"
    MACHINERY = "MACHINERY"
    VEHICLE = "VEHICLE"
    TOOLS = "TOOLS"
    INTANGIBLE = "INTANGIBLE"
    DEFERRED = "DEFERRED"


class Treatment(StrEnum):
    EXPENSE = "EXPENSE"
    LUMP_SUM_3Y = "LUMP_SUM_3Y"
    SMALL_ASSET_SPECIAL = "SMALL_ASSET_SPECIAL"
    STRAIGHT_LINE = "STRAIGHT_LINE"
    DECLINING_BALANCE = "DECLINING_BALANCE"
    DEFERRED_EQUAL = "DEFERRED_EQUAL"
    DEFERRED_OPTIONAL = "DEFERRED_OPTIONAL"


DEFERRED_TREATMENTS = {Treatment.DEFERRED_EQUAL, Treatment.DEFERRED_OPTIONAL}
IMMEDIATE_TREATMENTS = {Treatment.EXPENSE, Treatment.SMALL_ASSET_SPECIAL}


@dataclass(frozen=True)
class Usage:
    """事業で使う割合と、その適用期間。両端の日を含む。"""

    ratio: Ratio
    valid_from: date
    valid_to: date = date.max


@dataclass(frozen=True)
class Disposal:
    """除却、売却、家事への転用。繰延資産では、廃業した日。"""

    on: date


@dataclass(frozen=True)
class Asset:
    asset_class: AssetClass
    treatment: Treatment
    acquired_on: date
    service_started_on: date
    cost: int
    """取得価額。年分の経理方式に合わせた、税込または税抜の額。"""
    usages: tuple[Usage, ...]
    useful_life: int | None = None
    disposal: Disposal | None = None
    private_use_reduction: int = 0
    """家事用から転用した資産の、転用日までの減価の額。"""
    opening_year: int | None = None
    """帳簿の開始より前に取得した資産の、最初に計算する年分。"""
    opening_book: int | None = None
    opening_revised_cost: int | None = None
    """opening_year より前から改定償却率を使っているときの、改定取得価額。"""
    optional_amounts: Mapping[int, int] = field(default_factory=dict)
    """開業費の、利用者が決めた年分ごとの償却の額。均等償却では、廃業した年の額だけを使う。"""

    @property
    def first_year(self) -> int:
        return self.opening_year or self.service_started_on.year


class PreviousYear(Protocol):
    """直前の年分の結果のうち、次の年分の計算に使う値。YearResult と PreviousResult が当てはまる。"""

    @property
    def year(self) -> int: ...
    @property
    def closing_book(self) -> int: ...
    @property
    def revised_cost(self) -> int | None: ...


@dataclass(frozen=True)
class PreviousResult:
    """保存した行から作る、直前の年分の結果。"""

    year: int
    closing_book: int
    revised_cost: int | None = None


@dataclass(frozen=True)
class YearResult:
    """1 つの年分の結果。steps は計算の根拠。"""

    year: int
    opening_book: int
    base: int
    """償却の基礎になる金額。"""
    rate: Ratio | None
    rate_rule_set_id: str | None
    """償却率を引いた税マスタの適用期間の id。データベースを使わずに引いたときは None。"""
    months: int
    depreciation: int
    """償却費の全額。家事の分を含む。"""
    business_ratio: Ratio
    expense: int
    closing_book: int
    """未償却残高。除却や売却の年は、帳簿から除く前の額。"""
    revised_cost: int | None
    """改定償却率を使い始めた後の、改定取得価額。"""
    guarantee: int | None
    """償却保証額。定率法だけで使う。"""
    steps: tuple[Step, ...]

    @property
    def private_amount(self) -> int:
        """事業主貸にする、事業で使わない割合の額。"""
        return self.depreciation - self.expense
