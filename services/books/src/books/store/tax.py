"""税マスタの取込と、仕訳に使う消費税の値。"""

from dataclasses import dataclass
from datetime import date

import taxrules
from arithmetic import Ratio
from sqlalchemy import Connection
from taxrules import StoredRules, TaxYear, TransactionDate, codes

# このサービスが使う種類。ここに無い種類は取り込まない
CODES = (
    codes.CONSUMPTION_TAX_RATE,
    codes.TRANSITIONAL_CREDIT_RATIO,
    codes.CONSUMPTION_TAX_SPECIAL_RATIO,
    codes.DEEMED_PURCHASE_RATIO,
    codes.SMALL_ASSET_LIMIT,
    codes.SMALL_ASSET_SPECIAL_LIMIT,
    codes.LUMP_SUM_ASSET_RATIO,
    codes.DEPRECIATION_METHOD,
    codes.DEPRECIATION_FINAL_BOOK_AMOUNT,
    codes.STRAIGHT_LINE_RATE,
    codes.DECLINING_BALANCE_RATE,
    codes.OLD_STRAIGHT_LINE_RATE,
    codes.PRIVATE_USE_REDUCTION,
    codes.DEFERRED_ASSET_MONTHS,
    codes.BAD_DEBT_ALLOWANCE_RATIO,
    codes.CONSUMPTION_TAX_LIABILITY_LIMIT,
    codes.REDUCED_FOOD_DEEMED_PURCHASE_RATIO,
    codes.SIMPLIFIED_TAX_SALES_LIMIT,
    codes.FULL_INPUT_CREDIT_CONDITION,
    codes.TRANSITIONAL_CREDIT_PARTNER_LIMIT,
    codes.CONSUMPTION_TAX_BASE_ROUNDING,
    codes.CONSUMPTION_TAX_AMOUNT_ROUNDING,
    codes.CONSUMPTION_TAX_PAYMENT_ROUNDING,
    codes.CONSUMPTION_TAX_REFUND_ROUNDING,
    codes.LOCAL_CONSUMPTION_TAX_RATIO,
    codes.WITHHOLDING_TAX,
)


@dataclass(frozen=True)
class ConsumptionRate:
    """消費税と地方消費税を合わせた率と、その出所。"""

    rule_set_id: str
    ratio: Ratio


class DatabaseRules(StoredRules):
    """データベースの税マスタ。計算に渡すほか、仕訳に使う消費税の値を引く。"""

    def consumption_rate(self, day: date, rate_kind: str) -> ConsumptionRate:
        """day の率。税マスタに無ければ RuleMissingError にする。"""
        found = self.find(codes.CONSUMPTION_TAX_RATE, TransactionDate(day))
        assert found.id is not None
        return ConsumptionRate(found.id, found.ratio(rate_kind, "TOTAL"))

    def has_transitional_credit(self, day: date) -> bool:
        found = self.find_optional(codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(day))
        return found is not None and found.ratio().num > 0

    def transitional_period(self, day: date) -> str | None:
        """経過措置の割合が同じ期間を見分ける値。"""
        found = self.find_optional(codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(day))
        return found.id if found else None

    def special_codes(self, year: int) -> set[str]:
        """その年分に使える、2 割特例などの特例。"""
        found = self.find_optional(codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
        return {row.key1 for row in found.rows} if found else set()

    def simplified_categories(self, year: int) -> set[str]:
        """簡易課税の事業区分。"""
        found = self.find(codes.DEEMED_PURCHASE_RATIO, TaxYear(year))
        return {row.key1 for row in found.rows if row.key1.startswith("TYPE_")}


def load(connection: Connection) -> None:
    taxrules.load(connection, CODES)
