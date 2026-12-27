"""対象の行の選別と、税率ごとの集計。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

from arithmetic import Ratio
from taxrules import TransactionDate, codes

from books.domain.consumption_tax.model import (
    ConsumptionTaxInputError,
    Period,
    Rate,
    RateKind,
    Rules,
    TaxInput,
    TaxLine,
)

ORIGINAL_DATE_SIDES = {"SALE_RETURN", "PURCHASE_RETURN", "BAD_DEBT", "BAD_DEBT_RECOVERY"}
"""tax_date に元の取引の日が入る行。"""


@dataclass
class Group:
    """1 つの税率の、税込の合計。"""

    sales: dict[int | None, int] = field(default_factory=lambda: defaultdict(int))
    """事業区分ごとの売上。区分していない売上は None。"""
    returns: dict[int | None, int] = field(default_factory=lambda: defaultdict(int))
    bad_debt: int = 0
    recovery: int = 0
    purchases: int = 0
    transitional: dict[tuple[int, int], int] = field(default_factory=lambda: defaultdict(int))
    """経過措置の割合（分子、分母）ごとの仕入。"""
    inventory: dict[tuple[int, int], int] = field(default_factory=lambda: defaultdict(int))
    """棚卸資産の調整。控除の割合ごと。"""
    fully_credited: bool = False
    """みなし仕入率などに代えて、売上税額と同じ額を控除する税率か。"""


@dataclass
class Totaled:
    groups: dict[Rate, Group]
    export_sales: int = 0
    exempt_sales: int = 0
    transitional_by_partner: dict[str, int] = field(default_factory=lambda: defaultdict(int))


def rate_on(rules: Rules, day: date, kind: RateKind | None) -> Rate:
    if kind is None:
        raise ConsumptionTaxInputError("rate_kind", "課税の行に、税率の種類が無い")
    found = rules.find(codes.CONSUMPTION_TAX_RATE, TransactionDate(day))
    national, total = found.ratio(kind, "NATIONAL"), found.ratio(kind, "TOTAL")
    return Rate(national.num * (10_000 // national.den), total.num * (10_000 // total.den))


def select(data: TaxInput) -> list[TaxLine]:
    """その年分の計算に入れる行。"""
    end = date(data.year, 12, 31)
    periods = (*data.past_taxable_periods, Period(data.taxable_from, end))
    return [line for line in data.lines if _is_target(line, data, periods)]


def _is_target(line: TaxLine, data: TaxInput, periods: Sequence[Period]) -> bool:
    if line.treatment == "OUT_OF_SCOPE":
        return False
    if line.entry_date.year != data.year or line.entry_date < data.taxable_from:
        return False
    if line.side in ORIGINAL_DATE_SIDES:
        # 元の取引の時点で免税だったものは、税額を差し引けない
        if not any(p.covers(line.tax_date) for p in periods):
            return False
        return line.side != "BAD_DEBT_RECOVERY" or line.was_credited
    return line.tax_date >= data.taxable_from


def total(data: TaxInput, lines: Iterable[TaxLine], rules: Rules) -> Totaled:
    found = Totaled(groups=defaultdict(Group))
    for line in lines:
        if line.treatment == "TAXABLE":
            _add(found, line, rules)
        elif line.side == "SALE":
            if line.treatment == "EXPORT":
                found.export_sales += line.gross
            else:
                found.exempt_sales += line.gross
    for item in data.inventory:
        rate = rate_on(rules, item.purchased_on, item.rate_kind)
        ratio = Ratio(1, 1)
        if item.is_transitional:
            on = TransactionDate(item.purchased_on)
            ratio = rules.find(codes.TRANSITIONAL_CREDIT_RATIO, on).ratio()
        found.groups[rate].inventory[ratio.num, ratio.den] += item.cost
    found.groups = dict(sorted(found.groups.items()))
    return found


def _add(found: Totaled, line: TaxLine, rules: Rules) -> None:
    group = found.groups[rate_on(rules, line.tax_date, line.rate_kind)]
    if line.rate_kind == "REDUCED_FOOD" and rules.find_optional(
        codes.REDUCED_FOOD_DEEMED_PURCHASE_RATIO, TransactionDate(line.tax_date)
    ):
        group.fully_credited = True
    match line.side:
        case "SALE":
            group.sales[line.simplified_category] += line.gross
        case "SALE_RETURN":
            group.returns[line.simplified_category] += line.gross
        case "BAD_DEBT":
            group.bad_debt += line.gross
        case "BAD_DEBT_RECOVERY":
            group.recovery += line.gross
        case _:
            _add_purchase(found, group, line, rules)


def _add_purchase(found: Totaled, group: Group, line: TaxLine, rules: Rules) -> None:
    amount = line.gross if line.side == "PURCHASE" else -line.gross
    match line.invoice_status:
        case "QUALIFIED" | "LEDGER_ONLY":
            group.purchases += amount
        case "TRANSITIONAL":
            on = TransactionDate(line.tax_date)
            ratio = rules.find(codes.TRANSITIONAL_CREDIT_RATIO, on).ratio()
            group.transitional[ratio.num, ratio.den] += amount
            if line.partner_key is not None:
                found.transitional_by_partner[line.partner_key] += amount
        case "NONE":
            pass
        case _:
            raise ConsumptionTaxInputError("invoice_status", "課税仕入の行に、控除の根拠が無い")


def taxable_sales(
    lines: Iterable[TaxLine], period: Period, taxable: Sequence[Period], rules: Rules
) -> int:
    """期間の課税売上高。基準期間と特定期間の判定に使う。

    課税事業者だった期間は税抜、免税だった期間は税込のままの額とする。免税売上も含める。
    """
    sums: dict[Rate | None, int] = defaultdict(int)
    for line in lines:
        if line.side not in ("SALE", "SALE_RETURN") or not period.covers(line.entry_date):
            continue
        amount = line.gross if line.side == "SALE" else -line.gross
        if line.treatment == "TAXABLE":
            was_taxable = any(p.covers(line.entry_date) for p in taxable)
            rate = rate_on(rules, line.tax_date, line.rate_kind) if was_taxable else None
            sums[rate] += amount
        elif line.treatment == "EXPORT":
            sums[None] += amount
    return sum(
        amount if rate is None else amount * 10_000 // rate.gross for rate, amount in sums.items()
    )
