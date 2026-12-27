"""税マスタの取込と、仕訳に使う消費税の値。"""

from dataclasses import dataclass
from datetime import date

import taxrules
from arithmetic import Ratio
from service_platform.problems import unprocessable
from sqlalchemy import Connection
from taxrules import TaxYear, TransactionDate, codes

# このサービスが使う種類。ここに無い種類は取り込まない
CODES = (
    codes.CONSUMPTION_TAX_RATE,
    codes.TRANSITIONAL_CREDIT_RATIO,
    codes.CONSUMPTION_TAX_SPECIAL_RATIO,
    codes.DEEMED_PURCHASE_RATIO,
)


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


def special_codes(connection: Connection, year: int) -> set[str]:
    """その年分に使える、2 割特例などの特例。"""
    found = taxrules.find_optional(connection, codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
    return {row.key1 for row in found.rows} if found else set()


def simplified_categories(connection: Connection, year: int) -> set[str]:
    """簡易課税の事業区分。"""
    found = taxrules.find(connection, codes.DEEMED_PURCHASE_RATIO, TaxYear(year))
    return {row.key1 for row in found.rows}
