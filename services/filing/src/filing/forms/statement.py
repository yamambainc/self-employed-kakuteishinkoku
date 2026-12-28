"""決算書と収支内訳書の欄に入れる値。"""

from collections import defaultdict
from decimal import Decimal
from typing import Any

import closing_contract as contract
from closing_contract import model as m

from filing.domain.income_tax.ages import age_at_year_end
from filing.forms.values import SPECIAL_PROVISION, Value, relation, sum_of
from filing.types.calculation import Calculated

METHODS = {
    "STRAIGHT_LINE": "定額法",
    "DECLINING_BALANCE": "定率法",
    "LUMP_SUM_3Y": "一括償却",
    "DEFERRED_EQUAL": "均等償却",
    "DEFERRED_OPTIONAL": "任意償却",
}
# 貸借対照表の、負債の追加の行のうち、上の段に入る数
_UPPER_LIABILITIES = 7


# 損益と貸借


def income_statement(c: Calculated) -> dict[str, Any]:
    statement, incomes = c.content.income_statement, c.result.incomes
    lines: dict[str, int] = defaultdict(int)
    for row in statement.rows:
        lines[row.report_line] += row.amount
    revenue = lines["SALES"] + lines["HOME_CONSUMPTION"] + lines["OTHER_INCOME"]
    cost_subtotal = lines["OPENING_INVENTORY"] + lines["PURCHASES"]
    cost = cost_subtotal - lines["CLOSING_INVENTORY"]
    provisions = (
        lines["FAMILY_EMPLOYEE_SALARIES"]
        + lines["BAD_DEBT_ALLOWANCE_INDIVIDUAL"]
        + lines["BAD_DEBT_ALLOWANCE_COLLECTIVE"]
    )
    apart = {
        "OPENING_INVENTORY",
        "PURCHASES",
        "CLOSING_INVENTORY",
        "FAMILY_EMPLOYEE_SALARIES",
        "BAD_DEBT_ALLOWANCE_INDIVIDUAL",
        "BAD_DEBT_ALLOWANCE_COLLECTIVE",
    }
    expenses = sum(
        amount
        for name, amount in lines.items()
        if contract.REPORT_LINES[name].category == "EXPENSE" and name not in apart
    )
    # 収支内訳書で、「その他の経費」の外に行がある科目
    own_rows = ("WAGES", "OUTSOURCING", "DEPRECIATION", "BAD_DEBTS", "RENT", "INTEREST")
    before = revenue - cost - expenses + lines["BAD_DEBT_ALLOWANCE_REVERSAL"] - provisions
    deduction = incomes.blue_special_deduction - incomes.blue_special_deduction_real_estate
    real_estate = max(0, incomes.real_estate + incomes.blue_special_deduction_real_estate)
    # 上限額が 10 万円を超える控除は、様式の別の行に書く
    is_high = incomes.blue_special_deduction_limit > 100_000
    level = "high" if is_high else "low"
    monthly: dict[str, Value] = {
        "reduced_sales": statement.reduced_rate_sales_amount,
        "reduced_purchases": statement.reduced_rate_purchases_amount,
    }
    for x in statement.monthly:
        monthly[f"sales_{x.month}"] = x.sales_amount
        monthly[f"purchases_{x.month}"] = x.purchases_amount
    return {
        "lines": lines,
        "extra": {
            "EXPENSE_EXTRA": [
                {"name": a.name, "amount": a.amount}
                for row in statement.rows
                if row.report_line == "EXPENSE_EXTRA"
                for a in row.accounts
                if a.amount
            ]
        },
        "monthly": monthly,
        "statement": {
            "cost_subtotal": cost_subtotal,
            "cost": cost,
            "gross": revenue - cost,
            "expenses": expenses,
            "other_expenses": expenses - sum(lines[name] for name in own_rows),
            "after_expenses": revenue - cost - expenses,
            "reversals": lines["BAD_DEBT_ALLOWANCE_REVERSAL"],
            "provisions": provisions,
            "income_before_deductions": before,
            "blue_deduction": deduction,
            "family_deduction": incomes.white_family_deduction,
            "income": before - deduction - incomes.white_family_deduction,
        },
        "blue": {
            "real_estate": real_estate,
            "business": max(0, before),
            **dict.fromkeys(("high_from_real_estate", "high_from_business")),
            **dict.fromkeys(("low_from_real_estate", "low_from_business")),
            f"{level}_from_real_estate": incomes.blue_special_deduction_real_estate,
            f"{level}_from_business": deduction,
        },
    }


def balance_sheet(content: contract.ClosingContent) -> dict[str, Any]:
    opening: dict[str, int] = defaultdict(int)
    closing: dict[str, int] = defaultdict(int)
    extra: dict[str, list[dict[str, Any]]] = {"ASSET_EXTRA": [], "LIABILITY_EXTRA": []}
    totals = dict.fromkeys(
        ("opening_assets", "closing_assets", "opening_claims", "closing_claims"), 0
    )
    for row in content.balance_sheet.rows:
        opening[row.report_line] += row.opening_amount
        closing[row.report_line] += row.closing_amount
        if row.report_line in extra:
            extra[row.report_line] += [
                {"name": a.name, "opening": a.opening_amount, "closing": a.closing_amount}
                for a in row.accounts
                if a.opening_amount or a.closing_amount
            ]
        is_asset = (
            contract.REPORT_LINES[row.report_line].category == "ASSET"
            or row.report_line == "OWNER_DRAW"
        )
        side = "assets" if is_asset else "claims"
        totals[f"opening_{side}"] += row.opening_amount
        totals[f"closing_{side}"] += row.closing_amount
    totals["closing_claims"] += content.balance_sheet.income_amount
    liabilities = extra["LIABILITY_EXTRA"]
    return {
        "opening": opening,
        "closing": closing,
        "balance": {
            **totals,
            "ASSET_EXTRA": extra["ASSET_EXTRA"],
            "liabilities_upper": liabilities[:_UPPER_LIABILITIES],
            "liabilities_lower": liabilities[_UPPER_LIABILITIES:],
        },
    }


# 決算書の内訳


def breakdowns(c: Calculated) -> dict[str, Any]:
    content = c.content
    b, is_blue = content.breakdowns, content.settings.return_type == "BLUE"
    lines = {row.report_line: row.amount for row in content.income_statement.rows}
    sales = lines.get("SALES", 0)
    if is_blue:
        sales += lines.get("HOME_CONSUMPTION", 0) + lines.get("OTHER_INCOME", 0)
    allowance = b.bad_debt_allowance
    return {
        "sales": _partners(b.sales_by_partner, sales),
        "purchases": _partners(b.purchases_by_partner, lines.get("PURCHASES", 0)),
        "allowance": {
            "individual": allowance.individual_amount if allowance else None,
            "base": allowance.collective_base_amount if allowance else None,
            "limit": allowance.collective_limit_amount if allowance else None,
            "collective": allowance.collective_amount if allowance else None,
            "total": allowance.individual_amount + allowance.collective_amount
            if allowance
            else None,
        },
        "wages": _wages(b.wages, 4 if is_blue else 2),
        "employees": _employees(c),
        "depreciation": _depreciation(b.depreciation),
        "rents": [
            {
                **_payee(x.partner),
                "property": x.property,
                "key_money": x.key_money_amount,
                "rent": x.rent_amount,
                "expense": x.expense_amount,
            }
            for x in b.rents
        ],
        "interests": [
            {
                **_payee(x.partner),
                "debt": x.closing_debt_amount,
                "interest": x.interest_amount,
                "expense": x.expense_amount,
            }
            for x in b.interests
        ],
        "fees": [
            {
                **_payee(x.partner),
                "fee": x.fee_amount,
                "expense": x.expense_amount,
                "withheld": x.withheld_amount,
            }
            for x in b.professional_fees
        ],
    }


def _payee(partner: m.Partner) -> dict[str, Value]:
    return {"name": partner.name, "address": partner.address}


def _partners(items: list[m.PartnerAmount], total: int) -> dict[str, Any]:
    """上位 3 件と、それ以外の計。取引先の無い分は、それ以外に入れる。"""
    top = [(x.partner, x.amount) for x in items if x.partner and x.amount > 0][:3]
    return {
        "rows": [
            {
                **_payee(partner),
                # 様式には、先頭の T を付けずに書く
                "registration_no": (partner.registration_no or "").removeprefix("T") or None,
                "corporate_number": None if partner.registration_no else partner.corporate_number,
                "amount": amount,
            }
            for partner, amount in top
        ],
        "others": total - sum(amount for _, amount in top),
        "total": total,
    }


_WAGE_SUMS = ("months", "salary", "bonus", "total", "withheld")


def _wages(items: list[m.WageRow], limit: int) -> dict[str, Any]:
    """様式の行に入らない人は、「その他」にまとめる。"""
    rows = [
        {
            "name": x.name,
            "age": x.age,
            "months": x.months,
            "salary": x.salary_amount,
            "bonus": x.bonus_amount,
            "total": x.salary_amount + x.bonus_amount,
            "withheld": x.withheld_amount,
        }
        for x in items
    ]
    others = rows[limit:]
    return {
        "rows": rows[:limit],
        "other": {"count": len(others), **sum_of(others, _WAGE_SUMS)},
        "sum": sum_of(rows, _WAGE_SUMS),
    }


def _employees(c: Calculated) -> dict[str, Any]:
    rows = [
        {
            "name": x.name,
            "relation": relation(x),
            "age": age_at_year_end(x.birth_date, c.year),
            "months": x.worked_months,
            "salary": x.salary_amount,
            "bonus": x.bonus_amount,
            "total": x.salary_amount + x.bonus_amount,
            "withheld": x.withheld_amount,
        }
        for x in c.inputs.family
        if x.is_family_employee
    ]
    return {"rows": rows, "sum": sum_of(rows, _WAGE_SUMS)}


def _depreciation(items: list[m.DepreciationRow]) -> dict[str, Any]:
    rows = []
    for x in items:
        # すぐに経費にした資産は、特例のものだけを書く
        if x.treatment == "EXPENSE":
            continue
        is_special = x.treatment == "SMALL_ASSET_SPECIAL"
        rate: Value = None
        if x.treatment == "LUMP_SUM_3Y":
            rate = "1/3"
        elif x.rate_num is not None and x.rate_den:
            rate = Decimal(x.rate_num) / Decimal(x.rate_den)
        rows.append(
            {
                "name": x.name,
                "quantity": x.quantity,
                "acquired_on": x.acquired_on,
                "acquisition": x.acquisition_amount,
                "guarantee": x.guarantee_amount,
                "base": None if is_special else x.revised_cost_amount or x.base_amount,
                "method": METHODS.get(x.treatment),
                "life": x.useful_life_years,
                "rate": rate,
                "months": None if is_special else x.months,
                "ordinary": None if is_special else x.depreciation_amount,
                "depreciation": x.depreciation_amount,
                "business_percent": (
                    Decimal(x.business_num * 100) / Decimal(x.business_den)
                ).quantize(Decimal("0.01")),
                "expense": x.expense_amount,
                "closing_book": x.closing_book_amount,
                "remark": SPECIAL_PROVISION if is_special else None,
            }
        )
    return {
        "rows": rows,
        "sum": sum_of(rows, ("ordinary", "depreciation", "expense", "closing_book")),
    }
