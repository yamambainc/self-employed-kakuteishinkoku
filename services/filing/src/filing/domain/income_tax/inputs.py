"""計算の入力。決算からは、所得税の計算に使う値だけを受け取る。

氏名や支払者の名前は持たない。計算に使わず、根拠やエラーに出ることも防ぐため。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum


class ReturnType(StrEnum):
    BLUE = "BLUE"
    WHITE = "WHITE"


class ElectronicBooks(StrEnum):
    NONE = "NONE"
    SUPERIOR = "SUPERIOR"
    SEAMLESS = "SEAMLESS"


class Sent(StrEnum):
    NOT_SENT = "NOT_SENT"
    ON_TIME = "ON_TIME"
    LATE = "LATE"


@dataclass(frozen=True)
class Closing:
    """決算スナップショットのうち、所得税の計算に使う値。

    income_before_deductions は、青色申告特別控除と事業専従者控除を引く前の所得金額。
    """

    return_type: ReturnType
    revenue: int
    income_before_deductions: int
    family_salary: int = 0
    double_entry: bool = True
    balanced: bool = True
    withheld: int = 0
    unpaid_withheld: int = 0


class IncomeKind(StrEnum):
    """事業以外の所得の種類。"""

    REAL_ESTATE = "REAL_ESTATE"
    INTEREST = "INTEREST"
    DIVIDEND = "DIVIDEND"
    SALARY = "SALARY"
    PUBLIC_PENSION = "PUBLIC_PENSION"
    MISC_BUSINESS = "MISC_BUSINESS"
    MISC_OTHER = "MISC_OTHER"
    TRANSFER_SHORT = "TRANSFER_SHORT"
    TRANSFER_LONG = "TRANSFER_LONG"
    OCCASIONAL = "OCCASIONAL"
    GENERAL_STOCK = "GENERAL_STOCK"
    LISTED_STOCK = "LISTED_STOCK"
    LISTED_DIVIDEND = "LISTED_DIVIDEND"
    FUTURES = "FUTURES"


class CreditKind(StrEnum):
    """総合課税の配当の、配当控除の区分。"""

    STOCK = "STOCK"
    INVESTMENT_TRUST = "INVESTMENT_TRUST"
    NONE = "NONE"


@dataclass(frozen=True)
class OtherIncome:
    """1 件の所得。expense は、必要経費、取得費と譲渡費用、負債の利子など、収入から引く額。"""

    kind: IncomeKind
    revenue: int
    expense: int = 0
    withheld: int = 0
    unpaid_withheld: int = 0
    credit: CreditKind = CreditKind.NONE
    land_loan_interest: int = 0
    """不動産所得の、土地の取得のための借入金の利子。"""
    through_broker: bool = True
    """上場株式等の売却が、金融商品取引業者を通じたものか。"""


class LossKind(StrEnum):
    NET_LOSS = "NET_LOSS"
    VARIABLE_INCOME = "VARIABLE_INCOME"
    DISASTER_ASSET = "DISASTER_ASSET"
    CASUALTY_LOSS = "CASUALTY_LOSS"
    LISTED_STOCK = "LISTED_STOCK"
    FUTURES = "FUTURES"


@dataclass(frozen=True)
class LossCarryover:
    """前の年分までに差し引けずに残っている損失。"""

    origin_year: int
    kind: LossKind
    origin_return_type: ReturnType
    amount: int


class Disability(StrEnum):
    NONE = "NONE"
    GENERAL = "GENERAL"
    SPECIAL = "SPECIAL"


class Relation(StrEnum):
    SPOUSE = "SPOUSE"
    PARENT = "PARENT"
    """本人または配偶者の、父母や祖父母など。"""
    OTHER = "OTHER"


@dataclass(frozen=True)
class FamilyMember:
    """生計を一にする親族。income は、その人の合計所得金額。"""

    relation: Relation
    birth_date: date
    income: int = 0
    disability: Disability = Disability.NONE
    lives_together: bool = True
    family_employee: bool = False
    worked_months: int = 0
    salary: int = 0
    """青色事業専従者の、給料と賞与の合計。"""


class Declared(StrEnum):
    """本人の申告による控除の区分。所得の条件は計算で確かめる。"""

    SINGLE_PARENT = "SINGLE_PARENT"
    WIDOW = "WIDOW"
    WORKING_STUDENT = "WORKING_STUDENT"


@dataclass(frozen=True)
class Taxpayer:
    birth_date: date
    disability: Disability = Disability.NONE
    declared: frozenset[Declared] = frozenset()


class PremiumKind(StrEnum):
    SOCIAL_INSURANCE = "SOCIAL_INSURANCE"
    MUTUAL_AID = "MUTUAL_AID"
    LIFE_NEW = "LIFE_NEW"
    LIFE_OLD = "LIFE_OLD"
    PENSION_NEW = "PENSION_NEW"
    PENSION_OLD = "PENSION_OLD"
    MEDICAL_CARE = "MEDICAL_CARE"
    EARTHQUAKE = "EARTHQUAKE"
    OLD_LONG_TERM = "OLD_LONG_TERM"
    DONATION = "DONATION"


@dataclass(frozen=True)
class Medical:
    """医療費控除。self_medication なら、対象医薬品の支払額とする。"""

    paid: int
    reimbursed: int = 0
    self_medication: bool = False


@dataclass(frozen=True)
class Casualty:
    """雑損控除。disaster_related は、差引損失額のうち災害関連支出の額。"""

    loss: int
    reimbursed: int = 0
    disaster_related: int = 0


@dataclass(frozen=True)
class Payments:
    """支払った額をもとにする控除。種類ごとの合計で持つ。"""

    premiums: dict[PremiumKind, int] = field(default_factory=dict)
    medical: Medical | None = None
    casualty: Casualty | None = None


@dataclass(frozen=True)
class ReturnInput:
    year: int
    closing: Closing
    taxpayer: Taxpayer
    on_time: bool = True
    """申告書と決算書を、期限内に e-Tax で送信する、または送信したか。"""
    electronic_books: ElectronicBooks = ElectronicBooks.NONE
    revenue_two_years_ago: int | None = None
    """前々年分の事業所得と不動産所得の総収入金額のうち、大きい方。"""
    other_incomes: tuple[OtherIncome, ...] = ()
    carryovers: tuple[LossCarryover, ...] = ()
    family: tuple[FamilyMember, ...] = ()
    payments: Payments = field(default_factory=Payments)
    prepaid: int = 0
    """予定納税額。"""
