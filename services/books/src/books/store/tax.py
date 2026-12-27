"""税マスタの取込と、仕訳に使う消費税の値。"""

from dataclasses import dataclass
from datetime import date

import taxrules
from arithmetic import Ratio
from service_platform.problems import unprocessable
from sqlalchemy import Connection
from taxrules import Basis, RuleCode, RuleSet, TaxYear, TransactionDate, codes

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
class DatabaseRules:
    """計算に渡す、データベースの税マスタ。"""

    connection: Connection

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet:
        return taxrules.find(self.connection, code, on)

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None:
        return taxrules.find_optional(self.connection, code, on)


@dataclass(frozen=True)
class ConsumptionRate:
    """消費税と地方消費税を合わせた率と、その出所。"""

    rule_set_id: str
    ratio: Ratio


def load(connection: Connection) -> None:
    taxrules.load(connection, CODES)


def consumption_rate(connection: Connection, day: date, rate_kind: str) -> ConsumptionRate:
    try:
        found = taxrules.find(connection, codes.CONSUMPTION_TAX_RATE, TransactionDate(day))
    except taxrules.RuleMissingError as error:
        raise unprocessable(
            "tax_rule_missing",
            f"{day.isoformat()} の消費税率が、税マスタにありません",
            [("/lines", "税率を決める日を確かめてください")],
        ) from error
    assert found.id is not None
    return ConsumptionRate(found.id, found.ratio(rate_kind, "TOTAL"))


def has_transitional_credit(connection: Connection, day: date) -> bool:
    found = taxrules.find_optional(
        connection, codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(day)
    )
    return found is not None and found.ratio().num > 0


def transitional_period(connection: Connection, day: date) -> str | None:
    """経過措置の割合が同じ期間を見分ける値。"""
    found = taxrules.find_optional(
        connection, codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(day)
    )
    return found.id if found else None


def special_codes(connection: Connection, year: int) -> set[str]:
    """その年分に使える、2 割特例などの特例。"""
    found = taxrules.find_optional(connection, codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
    return {row.key1 for row in found.rows} if found else set()


def simplified_categories(connection: Connection, year: int) -> set[str]:
    """簡易課税の事業区分。"""
    found = taxrules.find(connection, codes.DEEMED_PURCHASE_RATIO, TaxYear(year))
    return {row.key1 for row in found.rows if row.key1.startswith("TYPE_")}
