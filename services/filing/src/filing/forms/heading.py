"""書類の見出し。申告する人と事業。所得税と消費税の書類で、同じ値を使う。"""

from typing import Any

from filing.types.inputs import Inputs, RefundAccount

ACCOUNT_TYPES = {
    "ORDINARY": "普通",
    "CURRENT": "当座",
    "TAX_RESERVE": "納税準備",
    "SAVINGS": "貯蓄",
}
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


def _account(a: RefundAccount) -> str:
    if a.is_postal and a.postal_symbol:
        return f"{a.bank_name} 記号 {a.postal_symbol} 番号 {a.account_number}"
    kind = ACCOUNT_TYPES[a.account_type] if a.account_type else ""
    parts = (a.bank_name, a.branch_name, kind, a.account_number)
    return " ".join(p for p in parts if p)
