"""消費税の率。"""

from datetime import date

from service_platform.problems import unprocessable
from taxrules import RuleMissingError

from books.store import tax
from books.usecase.context import Context


def consumption_rate(ctx: Context, day: date, rate_kind: str) -> tax.ConsumptionRate:
    try:
        return tax.consumption_rate(ctx.connection, day, rate_kind)
    except RuleMissingError as error:
        raise unprocessable(
            "tax_rule_missing",
            f"{day.isoformat()} の消費税率が、税マスタにありません",
            [("/lines", "税率を決める日を確かめてください")],
        ) from error
