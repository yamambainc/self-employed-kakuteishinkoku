"""確定申告書の欄に入れる値。"""

from collections import defaultdict
from dataclasses import asdict, fields
from typing import Any

import closing_contract as contract

from filing.domain import income_tax as tax
from filing.domain.income_tax.ages import age_at_year_end
from filing.forms.values import SPECIAL_PROVISION, Value, flag, relation
from filing.types.calculation import Calculated
from filing.types.inputs import DeductionInput, FamilyInput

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


def tax_return(c: Calculated) -> dict[str, Any]:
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
            "blue": flag(data.closing.return_type is tax.ReturnType.BLUE),
            "separate": flag(is_separate),
            "loss": flag(is_loss),
            "bookkeeping": 1 if data.electronic_books is tax.ElectronicBooks.SUPERIOR else 2,
            "single_parent": flag(
                has.widow_or_single_parent and tax.Declared.SINGLE_PARENT in declared
            ),
            "widow": flag(has.widow_or_single_parent and tax.Declared.WIDOW in declared),
            "working_student": flag(
                has.student_and_disability and tax.Declared.WORKING_STUDENT in declared
            ),
            "disabled": flag(disability is tax.Disability.GENERAL),
            "special_disabled": flag(disability is tax.Disability.SPECIAL),
            "special_spouse": flag(has.special_spouse),
            "specific_relatives": sum(s.result > 0 for s in specific),
            "self_medication": flag(has.medical and medical and medical.is_self_medication),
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
                    "under_16": flag(age_at_year_end(x.birth_date, c.year) < 16),
                }
                for i, x in listed
            ],
            "employees": [
                {
                    "name": x.name,
                    "birth_date": x.birth_date,
                    "relation": relation(x),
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
            "same_livelihood": flag(spouse and not c.result.deductions.spouse),
        },
        "local": {
            "collection": {"WITHHELD": 1, "SELF": 2, None: None}[person.resident_tax_collection],
            "apart_name": "、".join(x.name for x in apart) or None,
            "apart_address": "、".join(x.address or "" for x in apart) or None,
            "exempt_amount": person.business_tax_exempt_amount,
            "opened_or_closed": 2 if period.is_closed else flag(period.is_opened),
            "opened_or_closed_on": period.end
            if period.is_closed
            else period.start
            if period.is_opened
            else None,
            "other_prefecture": flag(person.has_other_prefecture_office),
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
        "relation": relation(x),
        "birth_date": x.birth_date,
        "disabled": flag(x.disability == "GENERAL"),
        "special_disabled": flag(x.disability == "SPECIAL"),
        "lives_apart": flag(not x.lives_together),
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
