"""税マスタの参照の API。どのサービスにも同じものを付け、そのサービスが使う種類だけを返す。"""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Literal, Protocol

from arithmetic import RuleReference
from fastapi import APIRouter, Depends, Query
from taxrules import Rule, RuleRow, RuleSet, list_rules, names

from service_platform.api import Output
from service_platform.database import Database
from service_platform.problems import not_found


class TaxRuleRate(Output):
    num: int
    den: int


class TaxRuleRow(Output):
    key1: str
    key2: str
    # 区分の名前
    name: str
    # この額以上、この額未満のときの値。上限が無ければ空。band は、画面に出す文
    band: str
    lower_amount: int
    upper_amount: int | None
    amount: int | None
    rate: TaxRuleRate | None
    offset_amount: int | None
    # 率を掛ける前に割る数と、切り捨てる単位の円
    pre_divisor: int | None
    pre_unit: int | None
    # 画面に出す値
    text: str


class TaxRuleSet(Output):
    valid_from: date
    # 終わりが決まっていなければ 9999-12-31
    valid_to: date
    source_title: str
    source_url: str
    rows: list[TaxRuleRow]


class TaxRuleSummary(Output):
    code: str
    name: str
    note: str | None
    date_basis: Literal["TAX_YEAR", "TRANSACTION_DATE", "PAYMENT_DATE", "ACQUISITION_DATE"]
    rounding_text: str | None


class TaxRule(TaxRuleSummary):
    sets: list[TaxRuleSet]


class TaxRuleList(Output):
    items: list[TaxRuleSummary]


class RuleUse(Output):
    """計算の根拠に出す、使った税マスタの値。"""

    code: str
    name: str
    # 区分、範囲、値を並べた文
    text: str
    values: dict[str, int | str]
    valid_from: date
    valid_to: date
    source_title: str
    source_url: str

    @staticmethod
    def of(found: RuleReference) -> RuleUse:
        return RuleUse(
            code=found.code,
            name=names.rule_name(found.code),
            text=names.reference_text(found.code, found.values),
            values=dict(found.values),
            valid_from=found.valid_from,
            valid_to=found.valid_to,
            source_title=found.source_title,
            source_url=found.source_url,
        )


class HasDatabase(Protocol):
    database: Database


def create_router(services: Callable[..., Any]) -> APIRouter:
    """services は、要求からサービスの道具の組を取り出す依存関係。"""
    router = APIRouter(tags=["税マスタ"])
    Found = Annotated[HasDatabase, Depends(services)]  # noqa: N806

    @router.get("/tax-rules", operation_id="listTaxRules", summary="使う税マスタの種類の一覧")
    def list_all(found: Found) -> TaxRuleList:
        with found.database.read() as connection:
            return TaxRuleList(
                items=[TaxRuleSummary(**_summary(rule)) for rule in list_rules(connection)]
            )

    @router.get(
        "/tax-rules/{code}",
        operation_id="getTaxRule",
        summary="1 つの種類の、適用期間ごとの値と出典",
        description="date を付けると、その日に使う適用期間だけを返す。",
    )
    def get(
        code: str, found: Found, day: Annotated[date | None, Query(alias="date")] = None
    ) -> TaxRule:
        with found.database.read() as connection:
            rule = next((r for r in list_rules(connection) if r.code == code), None)
        if rule is None:
            raise not_found("税マスタの種類")
        return TaxRule(
            **_summary(rule),
            sets=[
                _rule_set(x) for x in rule.sets if day is None or x.valid_from <= day <= x.valid_to
            ],
        )

    return router


def _summary(rule: Rule) -> dict[str, Any]:
    return {
        "code": rule.code,
        "name": rule.name,
        "note": names.note(rule.code),
        "date_basis": rule.date_basis,
        "rounding_text": names.rounding_text(rule.code),
    }


def _rule_set(found: RuleSet) -> TaxRuleSet:
    # 数字の区分は、数の順に並べる
    rows = sorted(found.rows, key=lambda r: (_order(r.key1), _order(r.key2), r.lower))
    return TaxRuleSet(
        valid_from=found.valid_from,
        valid_to=found.valid_to,
        source_title=found.source_title,
        source_url=found.source_url,
        rows=[_row(found, row) for row in rows],
    )


def _order(key: str) -> tuple[int, str]:
    return (int(key), "") if key.isdigit() else (0, key)


def _row(found: RuleSet, row: RuleRow) -> TaxRuleRow:
    return TaxRuleRow(
        key1=row.key1,
        key2=row.key2,
        name=names.row_name(found.code, row.key1, row.key2),
        band=names.band_text(row.lower, row.upper),
        lower_amount=row.lower,
        upper_amount=row.upper,
        amount=row.amount,
        rate=TaxRuleRate(num=row.ratio.num, den=row.ratio.den) if row.ratio else None,
        offset_amount=row.offset,
        pre_divisor=row.pre_divisor,
        pre_unit=row.pre_unit,
        text=names.value_text(found.code, found.reference(row).values),
    )
