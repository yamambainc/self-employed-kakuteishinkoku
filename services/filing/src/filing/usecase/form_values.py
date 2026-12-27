"""様式の欄に入れる値。

様式の定義の value と rows が、ここで作る名前を点で区切って指す。.xtx、転記の一覧、控えで、同じ値を使う。
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, fields
from datetime import date
from decimal import Decimal
from typing import Any

import closing_contract as contract
from closing_contract import model as m

from filing.domain import income_tax as tax
from filing.domain.income_tax.ages import age_at_year_end
from filing.usecase.calculation import Calculated, Inputs
from filing.usecase.input_types import DeductionInput, FamilyInput, RefundAccount

type Value = int | str | date | Decimal | None

ACCOUNT_TYPES = {
    "ORDINARY": "普通",
    "CURRENT": "当座",
    "TAX_RESERVE": "納税準備",
    "SAVINGS": "貯蓄",
}
METHODS = {
    "STRAIGHT_LINE": "定額法",
    "DECLINING_BALANCE": "定率法",
    "LUMP_SUM_3Y": "一括償却",
    "DEFERRED_EQUAL": "均等償却",
    "DEFERRED_OPTIONAL": "任意償却",
}
# 中小事業者の少額減価償却資産の特例
SPECIAL_PROVISION = "措法28の2"
_UPPER_LIABILITIES = 7


def _flag(is_on: object) -> int | None:
    return 1 if is_on else None


def _sum(rows: Iterable[Mapping[str, Any]], names: Iterable[str]) -> dict[str, int]:
    found = list(rows)
    return {name: sum(r[name] or 0 for r in found) for name in names}


def build(calculated: Calculated) -> dict[str, Any]:
    content = calculated.content
    return {
        **_person(calculated),
        **_statement(calculated),
        **_balance(content),
        **_breakdowns(calculated),
        **_return(calculated),
    }


# 見出し


_PERSON = (
    "name",
    "name_kana",
    "postal_code",
    "address",
    "birth_date",
    "occupation",
    "phone",
    "tax_office",
)


REFUND_ACCOUNT = "還付金の受取口座"


def missing_refund_account(given: Inputs, *, is_refund: bool) -> list[str]:
    """還付になるのに受取口座が無ければ、その欄の名前。様式では、還付のときだけ必須になる。"""
    has_account = given.taxpayer is not None and given.taxpayer.refund_account is not None
    return [REFUND_ACCOUNT] if is_refund and not has_account else []


def heading(given: Inputs, *, is_refund: bool) -> dict[str, Any]:
    """申告する人と事業。申告する人が未登録なら、空の値にする。"""
    person, business = given.taxpayer, given.business
    address = person.address if person else None
    return {
        "person": {
            **{name: getattr(person, name, None) for name in _PERSON},
            "january_address": (person.january_address if person else None) or address,
            "refund_account": _account(person.refund_account)
            if person and person.refund_account and is_refund
            else None,
        },
        "business": {
            **business.model_dump(exclude={"type", "revenue_two_years_ago_amount"}),
            "office_address": business.office_address or address,
            "office_phone": business.office_phone or (person.phone if person else None),
            # 雑所得（業務）の収支内訳書は作らないので、いつも営業等
            "statement_kind": 1,
        },
    }


def _person(c: Calculated) -> dict[str, Any]:
    period = c.content.period
    return {
        **heading(c.inputs, is_refund=bool(c.result.settlement.refundable)),
        "period": {
            "start": period.start,
            "end": period.end,
            "next_january": date(c.year + 1, 1, 1),
            "closed": _flag(period.is_closed),
            "closed_on": period.end if period.is_closed else None,
        },
    }


def _account(a: RefundAccount) -> str:
    if a.is_postal and a.postal_symbol:
        return f"{a.bank_name} 記号 {a.postal_symbol} 番号 {a.account_number}"
    kind = ACCOUNT_TYPES[a.account_type] if a.account_type else ""
    parts = (a.bank_name, a.branch_name, kind, a.account_number)
    return " ".join(p for p in parts if p)


# 損益と貸借


def _statement(c: Calculated) -> dict[str, Any]:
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


def _balance(content: contract.ClosingContent) -> dict[str, Any]:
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


def _breakdowns(c: Calculated) -> dict[str, Any]:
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
        "other": {"count": len(others), **_sum(others, _WAGE_SUMS)},
        "sum": _sum(rows, _WAGE_SUMS),
    }


def _relation(member: FamilyInput) -> str:
    return member.relation_name or ("配偶者" if member.relation == "SPOUSE" else "")


def _employees(c: Calculated) -> dict[str, Any]:
    rows = [
        {
            "name": x.name,
            "relation": _relation(x),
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
    return {"rows": rows, "sum": _sum(rows, _WAGE_SUMS)}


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
        "sum": _sum(rows, ("ordinary", "depreciation", "expense", "closing_book")),
    }


# 確定申告書


_GAINS = {"TRANSFER_SHORT": "譲渡（短期）", "TRANSFER_LONG": "譲渡（長期）", "OCCASIONAL": "一時"}
_KINDS = {
    "REAL_ESTATE": "不動産",
    "INTEREST": "利子",
    "DIVIDEND": "配当",
    "SALARY": "給与",
    "PUBLIC_PENSION": "雑（公的年金等）",
    "MISC_BUSINESS": "雑（業務）",
    "MISC_OTHER": "雑（その他）",
    "TRANSFER": "譲渡",
    "OCCASIONAL": "一時",
    "GENERAL_STOCK": "株式等の譲渡",
    "LISTED_STOCK": "上場株式等の譲渡",
    "LISTED_DIVIDEND": "上場株式等の配当",
    "FUTURES": "先物取引",
}
# 第四表の「繰越損失を差し引く計算」の行
_PAST = {
    ("NET_LOSS", "BLUE"): "blue",
    ("VARIABLE_INCOME", "BLUE"): "blue",
    ("DISASTER_ASSET", "BLUE"): "blue",
    ("VARIABLE_INCOME", "WHITE"): "variable",
    ("DISASTER_ASSET", "WHITE"): "disaster",
    ("CASUALTY_LOSS", "BLUE"): "casualty",
    ("CASUALTY_LOSS", "WHITE"): "casualty",
}


def _return(c: Calculated) -> dict[str, Any]:
    r, data = c.result, c.data
    i, n, o, t = r.incomes, r.netting, r.offsets, r.tax
    is_loss, is_separate = r.uses_loss_form, r.uses_separate_form
    revenues: dict[str, int] = defaultdict(int)
    for x in data.other_incomes:
        revenues[x.kind.value] += x.revenue
    declared = data.taxpayer.declared
    has = r.deductions
    kinds = {x.kind: x for x in c.inputs.deductions}
    disability = data.taxpayer.disability
    employees = [m for m in data.family if m.family_employee]
    white_amounts = [
        s.result for s in r.steps if s.target == "incomes.white_family_deduction" and s.rules
    ]
    specific = [s for s in r.steps if s.target == "deductions.specific_relative" and s.rules]
    medical = kinds.get("MEDICAL")
    deducted = r.after_carryover.deducted_from_comprehensive
    ordinary = i.business + i.real_estate + i.interest + i.dividend + i.salary + i.misc
    dividend_expense = sum(
        x.expense for x in data.other_incomes if x.kind is tax.IncomeKind.LISTED_DIVIDEND
    )
    return {
        "flags": {
            "blue": _flag(data.closing.return_type is tax.ReturnType.BLUE),
            "separate": _flag(is_separate),
            "loss": _flag(is_loss),
            "bookkeeping": 1 if data.electronic_books is tax.ElectronicBooks.SUPERIOR else 2,
            "single_parent": _flag(
                has.widow_or_single_parent and tax.Declared.SINGLE_PARENT in declared
            ),
            "widow": _flag(has.widow_or_single_parent and tax.Declared.WIDOW in declared),
            "working_student": _flag(
                has.student_and_disability and tax.Declared.WORKING_STUDENT in declared
            ),
            "disabled": _flag(disability is tax.Disability.GENERAL),
            "special_disabled": _flag(disability is tax.Disability.SPECIAL),
            "special_spouse": _flag(has.special_spouse),
            "specific_relatives": sum(s.result > 0 for s in specific),
            "self_medication": _flag(has.medical and medical and medical.is_self_medication),
        },
        "incomes": asdict(i),
        "netting": asdict(n),
        "offsets": asdict(o),
        "deductions": {f.name: getattr(has, f.name) for f in fields(has)},
        "tax": asdict(t),
        "settlement": asdict(r.settlement),
        "revenues": revenues,
        "first": {
            # 第三表か第四表を使うときは、そちらに書く
            "taxable": None if is_separate or is_loss else t.taxable,
            # 繰越損失を引いた後の額を書く
            "total": None if is_loss else r.after_carryover.comprehensive,
            "transfer_and_occasional": None if is_loss else n.transfer_and_occasional,
            "transfer_short": None if is_loss else i.transfer_short,
            "transfer_long": None if is_loss else i.transfer_long,
            "occasional": None if is_loss else i.occasional,
            # 公的年金等の雑所得がある人だけが書く
            "income_except_pension": n.total_income_except_pension
            if revenues.get("PUBLIC_PENSION")
            else None,
            "spouse_income": next(
                (x.income for x in data.family if x.relation is tax.Relation.SPOUSE), None
            )
            if has.special_spouse
            else None,
            "family_salary": sum(e.salary for e in employees) or i.white_family_deduction,
            "carryover": None if is_loss else deducted,
        },
        "separate": {
            "taxable_stock": t.taxable_separate.general_stock + t.taxable_separate.listed_stock,
            "taxable_dividend": t.taxable_separate.listed_dividend,
            "taxable_futures": t.taxable_separate.futures,
            "tax_stock": t.separate_tax.general_stock + t.separate_tax.listed_stock,
            "tax_dividend": t.separate_tax.listed_dividend,
            "tax_futures": t.separate_tax.futures,
        },
        "loss_form": {
            "ordinary": ordinary,
            "difference": asdict(o.difference_after),
            "difference_note": _changed(o.difference, o.difference_after),
            "special": asdict(o.special_deduction),
            "before": asdict(o.before),
            "before_note": _changed(o.deducted, o.before),
            "dividend_expense": dividend_expense,
            "dividend_difference": revenues["LISTED_DIVIDEND"] - dividend_expense,
            "stock_withheld": sum(
                x.withheld
                for x in data.other_incomes
                if x.kind in (tax.IncomeKind.GENERAL_STOCK, tax.IncomeKind.LISTED_STOCK)
            ),
            # 短期の額は別の行に書くので、長期と一時の 1/2 だけにする。赤字は 1/2 にしない
            "long_and_occasional": n.transfer_and_occasional
            - n.transfer_short
            + min(0, o.after.long),
            "total": n.total - n.net_loss,
            # 81 欄の赤字を、△ を付けたまま写す
            "blue_loss": -sum(x.amount for x in r.new_losses if x.kind is tax.LossKind.NET_LOSS),
            "income_for_deductions": r.after_carryover.total,
        },
        **_losses(c),
        **_second(c, employees, white_amounts),
    }


def _changed(before: tax.Gains, after: tax.Gains) -> dict[str, str | None]:
    """通算で変わった欄の下段に書く、通算の前の額。"""
    new = asdict(after)
    return {
        name: f"（{'△' if amount < 0 else ''}{abs(amount):,}）" if amount != new[name] else None
        for name, amount in asdict(before).items()
    }


def _losses(c: Calculated) -> dict[str, Any]:
    r = c.result
    new = dict.fromkeys((k.value for k in tax.LossKind), 0)
    for loss in r.new_losses:
        new[loss.kind.value] += loss.amount
    left = dict(new)
    past: dict[str, dict[str, dict[str, int]]] = {
        f"y{years}": {
            row: {"before": 0, "used": 0, "after": 0}
            for row in ("blue", "variable", "disaster", "casualty")
        }
        for years in (1, 2, 3)
    }
    # 純損失のほかは、分離課税の所得からも差し引く
    used = {"stock": 0, "dividend": 0, "futures": 0}
    for use in r.after_carryover.uses:
        loss = use.source
        left[loss.kind.value] += use.remaining
        used["stock"] += use.from_separate.general_stock + use.from_separate.listed_stock
        used["dividend"] += use.from_separate.listed_dividend
        used["futures"] += use.from_separate.futures
        row = _PAST.get((loss.kind.value, loss.origin_return_type.value))
        if use.expired or row is None:
            continue
        place = past[f"y{c.year - loss.origin_year}"][row]
        place["before"] += loss.amount
        place["used"] += use.used
        place["after"] += use.remaining
    return {"new": new, "left": left, "past": past, "used": used}


def _second(
    c: Calculated, employees: list[tax.FamilyMember], white_amounts: list[int]
) -> dict[str, Any]:
    """第二表。"""
    given, person, period = c.inputs, c.inputs.taxpayer, c.content.period
    assert person is not None
    deductions = given.deductions
    # 控除や住民税に関係する家族だけを書く
    spouse = next(
        (
            x
            for i, x in enumerate(given.family)
            if x.relation == "SPOUSE"
            and not x.is_family_employee
            and (i in c.dependents or c.result.deductions.spouse)
        ),
        None,
    )
    listed = [
        (i, x)
        for i, x in enumerate(given.family)
        if x.relation != "SPOUSE" and (i in c.dependents or i in c.specific_relatives)
    ]
    relatives = [x for _, x in listed]
    workers = [x for x in given.family if x.is_family_employee]
    apart = [
        x for x in (*([spouse] if spouse else []), *relatives, *workers) if not x.lives_together
    ]
    donations = [x for x in deductions if x.kind == "DONATION"]
    is_white = c.data.closing.return_type is tax.ReturnType.WHITE
    amounts = white_amounts if is_white else [e.salary for e in employees]
    casualty = next((x for x in deductions if x.kind == "CASUALTY"), None)
    has_special = any(
        x.treatment == "SMALL_ASSET_SPECIAL" and x.depreciation_amount
        for x in c.content.breakdowns.depreciation
    )
    return {
        "details": {
            "withheld": [*_business_withheld(c.content), *_other_withheld(c)],
            "gains": _gains(c),
            "special_provision": SPECIAL_PROVISION if has_special else None,
            "premiums": [
                {
                    "name": x.payee_name,
                    "amount": x.amount,
                    "unadjusted": x.amount - x.year_end_adjusted_amount,
                }
                for x in deductions
                if x.kind in ("SOCIAL_INSURANCE", "MUTUAL_AID")
            ],
            "relatives": [
                {
                    **_member(x),
                    # 特定親族特別控除の額を、万円の単位で書く
                    "specific": c.specific_relatives.get(i, 0) // 10_000,
                    "under_16": _flag(age_at_year_end(x.birth_date, c.year) < 16),
                }
                for i, x in listed
            ],
            "employees": [
                {
                    "name": x.name,
                    "birth_date": x.birth_date,
                    "relation": _relation(x),
                    "work": f"{x.worked_months} か月",
                    "amount": amount,
                }
                for x, amount in zip(
                    workers,
                    # 控除前の所得が赤字なら、白色の控除は無い
                    amounts or [0] * len(employees),
                    strict=True,
                )
            ],
        },
        "premiums": _by_kind(deductions),
        "unadjusted": _by_kind(deductions, unadjusted=True),
        "casualty": {
            "cause": casualty.casualty_cause if casualty else None,
            "happened_on": casualty.casualty_on if casualty else None,
            "asset": casualty.casualty_asset if casualty else None,
            "amount": casualty.amount if casualty else None,
            "reimbursed": casualty.reimbursed_amount if casualty else None,
            "disaster_related": casualty.disaster_related_amount if casualty else None,
        },
        "donation": {
            "name": f"{donations[0].payee_name}{' ほか' if donations[1:] else ''}"
            if donations
            else None,
            "address": donations[0].payee_address if donations else None,
            **{
                place: sum(x.amount for x in donations if x.donation_recipient == place)
                for place in ("HOMETOWN", "COMMUNITY_CHEST", "PREFECTURE", "CITY")
            },
        },
        "spouse": {
            **(_member(spouse) if spouse else dict.fromkeys(_MEMBER)),
            # 配偶者控除を受けない、同一生計配偶者
            "same_livelihood": _flag(spouse and not c.result.deductions.spouse),
        },
        "local": {
            "collection": {"WITHHELD": 1, "SELF": 2, None: None}[person.resident_tax_collection],
            "apart_name": "、".join(x.name for x in apart) or None,
            "apart_address": "、".join(x.address or "" for x in apart) or None,
            "exempt_amount": person.business_tax_exempt_amount,
            "opened_or_closed": 2 if period.is_closed else _flag(period.is_opened),
            "opened_or_closed_on": period.end
            if period.is_closed
            else period.start
            if period.is_opened
            else None,
            "other_prefecture": _flag(person.has_other_prefecture_office),
        },
    }


def _by_kind(items: list[DeductionInput], *, unadjusted: bool = False) -> dict[str, int]:
    """種類ごとの合計。unadjusted では、年末調整で控除を受けた額を除く。"""
    found = dict.fromkeys((k.value for k in tax.PremiumKind), 0)
    for x in items:
        if x.kind in found:
            found[x.kind] += x.amount - (x.year_end_adjusted_amount if unadjusted else 0)
    return found


_MEMBER = ("name", "relation", "birth_date", "disabled", "special_disabled", "lives_apart")


def _member(x: FamilyInput) -> dict[str, Value]:
    return {
        "name": x.name,
        "relation": _relation(x),
        "birth_date": x.birth_date,
        "disabled": _flag(x.disability == "GENERAL"),
        "special_disabled": _flag(x.disability == "SPECIAL"),
        "lives_apart": _flag(not x.lives_together),
    }


def _business_withheld(content: contract.ClosingContent) -> list[dict[str, Value]]:
    return [
        {
            "kind": "営業等",
            "description": "報酬",
            "place": w.partner.corporate_number or w.partner.address,
            "name": w.partner.name,
            "revenue": w.revenue_amount,
            "withheld": w.withheld_amount,
        }
        for w in content.withholdings
        if w.withheld_amount
    ]


def _other_withheld(c: Calculated) -> list[dict[str, Value]]:
    return [
        {
            "kind": _KINDS[x.kind],
            "description": x.description or None,
            "place": x.payer_place or None,
            "name": x.payer_name,
            "revenue": x.revenue_amount,
            "withheld": x.withheld_amount,
        }
        for x in c.inputs.other_incomes
        if x.withheld_amount
    ]


def _gains(c: Calculated) -> list[dict[str, Value]]:
    found: list[dict[str, Value]] = []
    for kind, name in _GAINS.items():
        items = [x for x in c.data.other_incomes if x.kind.value == kind]
        if items:
            revenue, expense = sum(x.revenue for x in items), sum(x.expense for x in items)
            found.append(
                {
                    "kind": name,
                    "revenue": revenue,
                    "expense": expense,
                    "difference": revenue - expense,
                }
            )
    return found
