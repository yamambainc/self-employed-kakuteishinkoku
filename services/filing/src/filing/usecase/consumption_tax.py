"""消費税の申告書と付表。取り込んだ決算の計算の結果を欄に割り当て、見出しと合わせて書類にする。"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import closing_contract as contract
from closing_contract import model as m
from service_platform.problems import Problem, conflict, unprocessable

from filing.forms import consumption_tax as fields
from filing.forms.definition import Form, find
from filing.forms.render import Rendered, render
from filing.types.etax import ClosingForm
from filing.types.reports import RenderedPage, Report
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
    # 一般用か簡易課税用か。使う手続が変わる
    closing_form: ClosingForm | None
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
    sheets = _sheets(content)
    if not sheets and _is_outdated(content):
        raise conflict(
            "form_not_available",
            "古い版のツールで締めた決算なので、申告書の欄の値がありません。"
            "決算を締め直してから、取り込み直してください",
        )
    forms = tuple(f for f in find(REPORT, year) if any(_belongs(s, f.form) for s in sheets))
    if {f.form for f in forms} != {_form_id(s) for s in sheets} or not forms:
        raise conflict(
            "form_not_available",
            f"{year} 年分の消費税の申告書の様式に、まだ対応していません",
        )
    given = Inputs.of(inputs.load(ctx, year))
    values = _values(content, sheets, given)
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
        closing_form=closing_form(tax),
        values=values,
        given=given,
        is_refund=is_refund,
        not_made=tuple(not_made(content)),
    )


def closing_form(tax: m.ConsumptionTax) -> ClosingForm | None:
    """計算の方法で決まる、申告書の種類。特例を使う年分でも変わらない。"""
    if tax.method is None:
        return None
    return "GENERAL" if tax.method == "STANDARD" else "SIMPLIFIED"


def _sheets(content: contract.ClosingContent) -> dict[str, fields.Sheet]:
    """欄の値。様式の欄が定まっていない年分では空。"""
    try:
        return fields.sheets(content.consumption_tax, content.year)
    except fields.FormUnavailableError:
        return {}


def _is_outdated(content: contract.ClosingContent) -> bool:
    """様式に対応している年分なのに、決算が計算の結果を持たないか。"""
    return content.consumption_tax.result is None and content.year <= fields.LAST_YEAR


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


def _values(
    content: contract.ClosingContent, found: dict[str, fields.Sheet], given: Inputs
) -> dict[str, Any]:
    year = content.year
    head = form_values.heading(given, is_refund=_is_refund(content.consumption_tax))
    # 値の無い欄は、割り当てに入っていない
    sheets: dict[str, dict[str, int | str | None]] = defaultdict(lambda: defaultdict(lambda: None))
    for name, cells in found.items():
        sheets[name].update(cells)
    return {
        **head,
        # 年の途中で課税事業者になった年分でも、個人事業者は暦年を書く
        "period": {"start": date(year, 1, 1), "end": date(year, 12, 31)},
        "sheets": sheets,
    }


def not_made(content: contract.ClosingContent) -> Iterator[tuple[str, str]]:
    """要るが、このツールでは作らない書類の、名前と理由。"""
    sheets = _sheets(content)
    if any(sheets.get(name, {}).get("G08") for name in ("SHA010-1", "SHA020-1")):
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
