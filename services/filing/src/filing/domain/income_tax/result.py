"""計算の結果。項目の後の数字は、令和 8 年分の申告書の欄を指す。"""

from __future__ import annotations

from dataclasses import dataclass, field

from arithmetic import Step

from filing.domain.income_tax.errors import Finding
from filing.domain.income_tax.inputs import LossCarryover


@dataclass(frozen=True)
class Incomes:
    """所得金額。損益通算の前の額で、申告書の所得の欄に書く。"""

    business_revenue: int  # ア
    business: int  # 1
    real_estate: int  # 3
    interest: int  # 4
    dividend: int  # 5
    salary: int  # 6
    public_pension: int  # 7
    misc_business: int  # 8
    misc_other: int  # 9
    misc: int  # 10
    transfer_short: int  # ケ（特別控除の後）
    transfer_long: int  # コ（特別控除の後）
    occasional: int  # サ（特別控除の後）
    general_stock: int  # 72。赤字は 0
    listed_stock: int  # 73。配当と通算した後。赤字は 0
    listed_dividend: int  # 74。譲渡損失と通算した後
    futures: int  # 75。赤字は 0
    blue_special_deduction: int  # 59
    blue_special_deduction_real_estate: int  # 59 のうち、不動産所得から引いた額
    blue_special_deduction_limit: int
    white_family_deduction: int  # 58（白色）


@dataclass(frozen=True)
class Netting:
    """損益通算の後の額。"""

    ordinary: int
    transfer_short: int
    transfer_long: int
    occasional: int
    transfer_and_occasional: int  # 11
    total: int  # 12。赤字は 0
    net_loss: int
    total_income: int
    """合計所得金額。繰越控除の前で、分離課税の所得を含む。"""
    total_income_except_pension: int  # 56


@dataclass(frozen=True)
class Separate:
    """分離課税の、種類ごとの額。"""

    general_stock: int = 0
    listed_stock: int = 0
    listed_dividend: int = 0
    futures: int = 0

    def sum(self) -> int:
        return self.general_stock + self.listed_stock + self.listed_dividend + self.futures


@dataclass(frozen=True)
class Gains:
    """総合課税の譲渡（短期、長期）と一時。赤字は負にする。"""

    short: int = 0
    long: int = 0
    occasional: int = 0


@dataclass(frozen=True)
class Offsets:
    """第四表（一）に書く、損益通算の途中の額。"""

    difference: Gains
    """収入 − 必要経費など。"""
    difference_after: Gains
    """短期と長期の間で通算した後。"""
    special_deduction: Gains
    deducted: Gains
    """特別控除の後。"""
    before: Gains
    """譲渡の赤字を一時と通算した後。経常所得との通算の前。"""
    after: Gains
    """経常所得と通算した後。1/2 にする前。"""
    listed_stock: int
    """上場株式等の譲渡。配当と通算する前の額で、繰り越せない赤字は除く。"""


@dataclass(frozen=True)
class CarryoverUse:
    """1 件の繰越損失の動き。"""

    source: LossCarryover
    used: int
    remaining: int
    """翌年に繰り越せる額。期限が切れる分は含まない。"""
    expired: bool
    from_separate: Separate
    """分離課税の所得から差し引いた額。"""


@dataclass(frozen=True)
class AfterCarryover:
    """繰越控除の後の所得。"""

    comprehensive: int
    separate: Separate
    uses: tuple[CarryoverUse, ...]
    deducted_from_comprehensive: int  # 62（第四表を使わないとき）
    total: int = field(init=False)
    """総所得金額等。"""

    def __post_init__(self) -> None:
        object.__setattr__(self, "total", self.comprehensive + self.separate.sum())


@dataclass(frozen=True)
class Deductions:
    social_insurance: int  # 13
    mutual_aid: int  # 14
    life_insurance: int  # 15
    earthquake_insurance: int  # 16
    widow_or_single_parent: int  # 17、18
    student_and_disability: int  # 19、20
    spouse: int  # 21、22
    dependent: int  # 23
    specific_relative: int  # 24
    basic: int  # 25
    casualty: int  # 27
    medical: int  # 28
    donation: int  # 29
    special_spouse: bool
    """配偶者特別控除か。57 欄を書くかどうかに使う。"""

    subtotal: int = field(init=False)  # 26
    total: int = field(init=False)  # 30

    def __post_init__(self) -> None:
        subtotal = (
            self.social_insurance
            + self.mutual_aid
            + self.life_insurance
            + self.earthquake_insurance
            + self.widow_or_single_parent
            + self.student_and_disability
            + self.spouse
            + self.dependent
            + self.specific_relative
            + self.basic
        )
        object.__setattr__(self, "subtotal", subtotal)
        object.__setattr__(self, "total", subtotal + self.casualty + self.medical + self.donation)


@dataclass(frozen=True)
class Tax:
    taxable: int  # 31、78
    taxable_separate: Separate  # 81 から 83
    comprehensive_tax: int  # 86
    separate_tax: Separate  # 89 から 91
    calculated: int  # 32、94
    dividend_credit: int  # 33
    after_credits: int  # 42、44
    reconstruction: int  # 45
    defense: int
    total: int  # 46


@dataclass(frozen=True)
class Settlement:
    withheld: int  # 49
    declared: int  # 50。還付は負
    prepaid: int  # 51
    payable: int  # 52
    refundable: int  # 53
    misc_and_occasional_withheld: int  # 60
    unpaid_withheld: int  # 61


@dataclass(frozen=True)
class IncomeTaxResult:
    year: int
    incomes: Incomes
    netting: Netting
    offsets: Offsets
    after_carryover: AfterCarryover
    deductions: Deductions
    tax: Tax
    settlement: Settlement
    new_losses: tuple[LossCarryover, ...]
    """この年分に生じて、翌年に繰り越す損失。"""
    uses_loss_form: bool
    """第四表を使うか。"""
    uses_separate_form: bool
    """第三表を使うか。"""
    problems: tuple[Finding, ...]
    """検算で合わなかった条件。空でなければ、書類を出力しない。"""
    confirmations: tuple[Finding, ...]
    """利用者に確かめてもらうこと。書類の出力は止めない。"""
    steps: tuple[Step, ...]
