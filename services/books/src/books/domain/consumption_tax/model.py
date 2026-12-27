"""消費税の計算の入力と結果の型。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Literal, Protocol

from arithmetic import Ratio, RuleReference, Step
from taxrules import Basis, RuleCode, RuleSet

type Side = Literal[
    "SALE", "SALE_RETURN", "PURCHASE", "PURCHASE_RETURN", "BAD_DEBT", "BAD_DEBT_RECOVERY"
]
type Treatment = Literal["TAXABLE", "EXPORT", "EXEMPT", "OUT_OF_SCOPE"]
type RateKind = Literal["STANDARD", "REDUCED_FOOD", "REDUCED_NEWSPAPER"]
type InvoiceStatus = Literal["QUALIFIED", "LEDGER_ONLY", "TRANSITIONAL", "NONE"]


class ConsumptionTaxInputError(ValueError):
    """入力が足りないか、食い違っている。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Rules(Protocol):
    """税マスタを引く処理。taxrules.RuleBook が当てはまる。"""

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet: ...

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None: ...


class Method(StrEnum):
    STANDARD = "STANDARD"
    SIMPLIFIED = "SIMPLIFIED"


@dataclass(frozen=True)
class TaxLine:
    """税区分の付いた仕訳行。

    gross は税込の対価。その side の本来の向きを正とし、反対仕訳の行は負にする。
    """

    side: Side
    treatment: Treatment
    entry_date: date
    tax_date: date
    gross: int
    rate_kind: RateKind | None = None
    invoice_status: InvoiceStatus | None = None
    simplified_category: int | None = None
    """簡易課税の事業区分。1 から 6。"""
    was_credited: bool = True
    """貸倒れの回収の行で、もとの貸倒れの税額を控除したか。"""
    partner_key: str | None = field(default=None, repr=False)
    """経過措置の、相手ごとの上限の判定に使う。"""


@dataclass(frozen=True)
class Period:
    """両端の日を含む期間。"""

    start: date
    end: date

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class InventoryAdjustment:
    """免税と課税が切り替わるときの、棚卸資産の調整。cost は税込の取得費用。

    免税から課税になった年の期首の分は正、翌年に免税になる年の期末の分は負にする。
    """

    cost: int
    rate_kind: RateKind
    purchased_on: date
    is_transitional: bool = False
    """経過措置の対象の仕入れか。そうなら、仕入の日の控除割合だけを調整する。"""


class Answer(StrEnum):
    """帳簿に無い課税売上げの有無。"""

    NONE = "NONE"
    EXISTS = "EXISTS"


@dataclass(frozen=True)
class TaxInput:
    """1 つの年分の計算の入力。"""

    year: int
    method: Method
    taxable_from: date
    lines: tuple[TaxLine, ...]
    uses_special: bool = False
    """2 割特例または 3 割特例を使うか。"""
    past_taxable_periods: tuple[Period, ...] = ()
    """前の年分までに課税事業者だった期間。返品や貸倒れの、元の取引の判定に使う。"""
    other_taxable_sales: Answer | None = Answer.NONE
    base_period_sales: int | None = None
    """基準期間の課税売上高。申告書に書く。"""
    inventory: tuple[InventoryAdjustment, ...] = ()
    interim_national: int = 0
    interim_local: int = 0


@dataclass(frozen=True, order=True)
class Rate:
    """消費税（国）の率と、地方消費税を合わせた率。1 万分の 1 を単位とする。"""

    national: int
    total: int

    @property
    def gross(self) -> int:
        """税込の額の、分母。"""
        return 10_000 + self.total


@dataclass(frozen=True)
class RateColumn:
    """税率ごとの額。付表の 1 列にあたる。"""

    consideration: int  # 課税資産の譲渡等の対価の額（税抜）
    base: int  # 課税標準額
    tax: int  # 課税標準額に対する消費税額
    credit: int  # 控除対象仕入税額
    returns: int  # 返還等対価に係る税額
    bad_debt: int  # 貸倒れに係る税額
    recovery: int  # 貸倒回収に係る消費税額
    excess: int = 0  # 控除過大調整税額

    @property
    def deduction(self) -> int:
        return self.credit + self.returns + self.bad_debt

    @property
    def basis(self) -> int:
        """みなし仕入率と特例の割合を掛ける、基礎となる消費税額。"""
        return max(0, self.tax + self.recovery - self.returns)


@dataclass(frozen=True)
class PurchaseColumn:
    """本則課税の、税率ごとの仕入の額。"""

    gross: int
    tax: int
    transitional_gross: int
    transitional_tax: int
    inventory_tax: int

    @property
    def total(self) -> int:
        return self.tax + self.transitional_tax + self.inventory_tax


@dataclass(frozen=True)
class StandardDetail:
    purchases: Mapping[Rate, PurchaseColumn]
    net_sales: Mapping[Rate, int]
    """返品と値引きを引いた後の、税抜の課税売上。"""
    export_sales: int
    exempt_sales: int

    @property
    def taxable_sales(self) -> int:
        return sum(self.net_sales.values()) + self.export_sales

    @property
    def total_sales(self) -> int:
        return self.taxable_sales + self.exempt_sales


@dataclass(frozen=True)
class SimplifiedFormula:
    """控除対象仕入税額の計算式。categories が空なら原則、1 つか 2 つなら 75% の特例。"""

    categories: tuple[int, ...]
    credits: Mapping[Rate, int]

    @property
    def total(self) -> int:
        return sum(self.credits.values())


@dataclass(frozen=True)
class SimplifiedDetail:
    net_sales: Mapping[Rate, int]
    sales_by_category: Mapping[tuple[Rate, int], int]
    """返品と値引きを引いた後の、事業区分ごとの税抜の課税売上。"""
    tax_by_category: Mapping[tuple[Rate, int], int]
    export_sales: int
    formulas: tuple[SimplifiedFormula, ...]
    chosen: SimplifiedFormula

    @property
    def categories(self) -> tuple[int, ...]:
        return tuple(sorted({c for _, c in self.sales_by_category}))


@dataclass(frozen=True)
class SpecialDetail:
    code: str
    """税マスタの特例の名前。TWENTY_PERCENT か THIRTY_PERCENT。"""


@dataclass(frozen=True)
class Totals:
    """合計と、納付または還付の額。項目の後の数字は、申告書の第一表の欄を指す。"""

    base: int  # 1
    tax: int  # 2
    excess: int  # 3
    credit: int  # 4
    returns: int  # 5
    bad_debt: int  # 6
    national_refund: int  # 8
    national: int  # 9
    interim_national: int  # 10
    local_refund: int  # 19
    local: int  # 20
    interim_local: int  # 21

    @property
    def deduction(self) -> int:  # 7
        return self.credit + self.returns + self.bad_debt

    @property
    def national_payable(self) -> int:  # 11
        return max(0, self.national - self.interim_national)

    @property
    def interim_national_refund(self) -> int:  # 12
        return max(0, self.interim_national - self.national)

    @property
    def local_payable(self) -> int:  # 22
        return max(0, self.local - self.interim_local)

    @property
    def interim_local_refund(self) -> int:  # 23
        return max(0, self.interim_local - self.local)

    @property
    def balance(self) -> int:  # 26。還付は負
        return (
            self.national_payable
            + self.local_payable
            - self.national_refund
            - self.interim_national_refund
            - self.local_refund
            - self.interim_local_refund
        )

    @property
    def annual(self) -> int:
        """中間納付を引く前の年税額。還付は負。"""
        return self.national + self.local - self.national_refund - self.local_refund


@dataclass(frozen=True)
class TaxResult:
    year: int
    method: Method
    columns: Mapping[Rate, RateColumn]
    totals: Totals
    detail: StandardDetail | SimplifiedDetail | SpecialDetail
    base_period_sales: int | None
    steps: tuple[Step, ...]


class StopReason(StrEnum):
    OTHER_TAXABLE_SALES = "OTHER_TAXABLE_SALES"
    """帳簿に無い課税売上げがある、または確認していない。"""
    PARTIAL_INPUT_CREDIT = "PARTIAL_INPUT_CREDIT"
    """仕入税額の全額を控除できない。"""
    TRANSITIONAL_PARTNER_LIMIT = "TRANSITIONAL_PARTNER_LIMIT"
    """1 人の相手からの、経過措置の仕入れが上限を超える。"""


@dataclass(frozen=True)
class Stopped:
    """計算を止めた理由。"""

    reasons: tuple[StopReason, ...]


class Trace:
    def __init__(self) -> None:
        self._steps: list[Step] = []

    def step(
        self,
        formula: str,
        inputs: Mapping[str, int | str],
        result: int,
        *rules: RuleReference,
        target: str,
    ) -> int:
        """target は、結果の項目の名前。税率ごとの項目は columns.7.8%.tax のように書く。"""
        self._steps.append(Step(formula, dict(inputs), result, rules, target))
        return result

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(self._steps)


def percent(ratio: Ratio) -> str:
    return f"{ratio.num}/{ratio.den}"
