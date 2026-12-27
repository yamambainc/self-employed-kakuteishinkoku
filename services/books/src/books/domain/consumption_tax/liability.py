"""納税義務と、選べる計算方法の判定。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from taxrules import RuleSet, TaxYear, codes

from books.domain.consumption_tax.model import Rules


class LiabilityReason(StrEnum):
    REGISTERED = "REGISTERED"
    ELECTED = "ELECTED"
    BASE_PERIOD_SALES = "BASE_PERIOD_SALES"
    SPECIFIED_PERIOD_SALES = "SPECIFIED_PERIOD_SALES"
    RESTRICTED = "RESTRICTED"


@dataclass(frozen=True)
class LiabilityInput:
    year: int
    is_registered: bool
    """適格請求書発行事業者の登録を、その年に受けているか。"""
    has_elected: bool
    """課税事業者選択届出書の効力があるか。"""
    base_period_sales: int | None
    """基準期間の課税売上高。分からなければ None。"""
    specified_period_sales: int | None
    specified_period_salary: int | None = None
    """特定期間の給与等の支払額。入力があれば、課税売上高の代わりに使える。"""
    is_restricted: bool = False
    """調整対象固定資産を買ったことなどで、免税事業者になれない年か。"""


@dataclass(frozen=True)
class Liability:
    reasons: tuple[LiabilityReason, ...]
    unknown: tuple[LiabilityReason, ...]
    """金額が無いため、判定できなかった条件。"""

    @property
    def is_taxable(self) -> bool | None:
        """課税事業者か。判定できなければ None。"""
        if self.reasons:
            return True
        return None if self.unknown else False


def judge_liability(data: LiabilityInput, rules: Rules) -> Liability:
    limits = rules.find(codes.CONSUMPTION_TAX_LIABILITY_LIMIT, TaxYear(data.year))
    reasons = []
    unknown = []
    if data.is_registered:
        reasons.append(LiabilityReason.REGISTERED)
    if data.has_elected:
        reasons.append(LiabilityReason.ELECTED)
    if data.is_restricted:
        reasons.append(LiabilityReason.RESTRICTED)
    for reason, over in (
        (LiabilityReason.BASE_PERIOD_SALES, _over_base(data, limits)),
        (LiabilityReason.SPECIFIED_PERIOD_SALES, _over_specified(data, limits)),
    ):
        if over is None:
            unknown.append(reason)
        elif over:
            reasons.append(reason)
    return Liability(tuple(reasons), tuple(unknown))


def _over_base(data: LiabilityInput, limits: RuleSet) -> bool | None:
    if data.base_period_sales is None:
        return None
    return data.base_period_sales > limits.amount("BASE_PERIOD_SALES")


def _over_specified(data: LiabilityInput, limits: RuleSet) -> bool | None:
    """課税売上高と給与等の支払額のどちらかが境界額以下なら、当たらない。"""
    checks = [
        None if amount is None else amount > limits.amount(key)
        for amount, key in (
            (data.specified_period_sales, "SPECIFIED_PERIOD_SALES"),
            (data.specified_period_salary, "SPECIFIED_PERIOD_SALARY"),
        )
    ]
    if False in checks:
        return False
    if checks[0] is None:
        return None
    return True


def special_code(year: int, rules: Rules) -> str | None:
    """その年分に使える特例の名前。無ければ None。"""
    found = rules.find_optional(codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
    return found.rows[0].key1 if found else None


def can_use_special(data: LiabilityInput, rules: Rules) -> bool | None:
    """2 割特例または 3 割特例を使えるか。登録をしなければ免税だった年に限る。"""
    if special_code(data.year, rules) is None or not data.is_registered:
        return False
    liability = judge_liability(data, rules)
    if set(liability.reasons) - {LiabilityReason.REGISTERED}:
        return False
    return None if liability.unknown else True


def can_use_simplified(
    year: int, base_period_sales: int | None, rules: Rules, *, has_notice: bool
) -> bool | None:
    """簡易課税を使えるか。has_notice は、簡易課税制度選択届出書の効力があるか。"""
    if not has_notice:
        return False
    if base_period_sales is None:
        return None
    limits = rules.find(codes.SIMPLIFIED_TAX_SALES_LIMIT, TaxYear(year))
    return base_period_sales <= limits.amount("BASE_PERIOD_SALES")
