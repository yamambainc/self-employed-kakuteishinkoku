"""消費税の申告書と付表。取り込んだ決算の欄の値を、見出しと合わせて書類にする。計算はしない。"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal

import closing_contract as contract
from closing_contract import model as m
from service_platform.problems import Problem, conflict, unprocessable

from filing.forms.definition import Form, Report, find
from filing.forms.render import Rendered, RenderedPage, render
from filing.usecase import closings, form_values, inputs
from filing.usecase.calculation import Inputs
from filing.usecase.context import Context

REPORT: Final[Report] = "consumption-tax-return"


@dataclass(frozen=True)
class Return:
    """1 つの年分の、申告書と付表の欄の値。"""

    year: int
    is_trial: bool
    title: str
    forms: tuple[Form, ...]
    rendered: Rendered
    # 決算の申告書の種類。使う手続が変わる
    closing_form: Literal["GENERAL", "SIMPLIFIED"] | None
    values: dict[str, Any]
    given: Inputs
    is_refund: bool
    # 要るが作らない書類の、名前と理由
    not_made: tuple[tuple[str, str], ...]


def load(ctx: Context, year: int) -> Return:
    """書類の欄の値。所得税の計算ができない年分でも作れる。作れなければ理由をエラーにする。"""
    found = closings.active(ctx, year)
    if found is None:
        raise conflict("closing_not_imported", "決算を取り込んでいません")
    content = found[1]
    tax = content.consumption_tax
    if tax.status == "EXEMPT":
        raise conflict("report_not_applicable", "消費税は免税なので、申告書はありません")
    if tax.status == "NOT_CALCULATED":
        raise conflict(
            "consumption_tax_not_calculated",
            f"決算で、消費税の計算を止めています。{tax.reason or ''}",
        )
    forms = tuple(f for f in find(REPORT, year) if any(_belongs(s, f.form) for s in tax.values))
    if {f.form for f in forms} != {_form_id(s) for s in tax.values} or not forms:
        raise conflict(
            "form_not_available",
            f"{year} 年分の消費税の申告書の様式に、まだ対応していません",
        )
    given = Inputs.of(inputs.load(ctx, year))
    values = _values(year, content, given)
    # 申告書を先に、付表を後に並べる
    forms = tuple(sorted(forms, key=lambda f: f.form))
    pages: list[RenderedPage] = []
    missing: list[str] = []
    for form in forms:
        rendered = render(form, values)
        pages += rendered.pages
        missing += rendered.missing
    is_refund = _is_refund(tax)
    missing += form_values.missing_refund_account(given, is_refund=is_refund)
    return Return(
        year=year,
        is_trial=content.kind == "TRIAL",
        title=forms[0].title,
        forms=forms,
        rendered=Rendered(pages, missing),
        closing_form=tax.form,
        values=values,
        given=given,
        is_refund=is_refund,
        not_made=tuple(not_made(tax)),
    )


def _is_refund(tax: m.ConsumptionTax) -> bool:
    return (tax.balance_amount or 0) < 0


def _form_id(sheet: str) -> str:
    """欄の値の「SHA010-1」のような名前から、帳票の ID を取り出す。"""
    return sheet.split("-", maxsplit=1)[0]


def _belongs(sheet: str, form: str) -> bool:
    return _form_id(sheet) == form


def check_complete(found: Return) -> None:
    """確定版に要る欄がそろっていること。"""
    if found.rendered.missing:
        raise unprocessable(
            "required_field_missing",
            "書類の必須の欄に値がありません。申告情報を入力してください",
            [(f"/{name}", "値がありません") for name in found.rendered.missing],
        )


def _values(year: int, content: contract.ClosingContent, given: Inputs) -> dict[str, Any]:
    tax = content.consumption_tax
    head = form_values.heading(given, is_refund=_is_refund(tax))
    # 決算は、値の無い欄を省いて渡す
    sheets: dict[str, dict[str, int | str | None]] = defaultdict(lambda: defaultdict(lambda: None))
    for name, cells in tax.values.items():
        sheets[name].update(cells)
    return {
        **head,
        # 年の途中で課税事業者になった年分でも、個人事業者は暦年を書く
        "period": {"start": date(year, 1, 1), "end": date(year, 12, 31)},
        "sheets": sheets,
    }


def not_made(tax: m.ConsumptionTax) -> Iterator[tuple[str, str]]:
    """要るが、このツールでは作らない書類の、名前と理由。"""
    if tax.values.get("SHA010-1", {}).get("G08") or tax.values.get("SHA020-1", {}).get("G08"):
        yield (
            "消費税の還付申告に関する明細書（個人事業者用）",
            "控除不足還付税額がある。申告書に必ず添える",
        )


def problem(ctx: Context, year: int) -> Problem | None:
    """申告書を作れない理由。作れるなら None。"""
    try:
        load(ctx, year)
    except Problem as error:
        return error
    return None
