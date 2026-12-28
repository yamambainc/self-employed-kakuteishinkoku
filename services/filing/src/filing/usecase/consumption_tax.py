"""消費税の申告書と付表。書類を作れる年分かを確かめ、欄の値をそろえる。"""

from dataclasses import dataclass
from typing import Any

from service_platform.problems import Problem, conflict, unprocessable

from filing.forms import consumption_tax as fields
from filing.forms.definition import Form
from filing.forms.heading import missing_refund_account
from filing.forms.render import Rendered, render
from filing.types.etax import ClosingForm
from filing.types.inputs import Inputs
from filing.types.reports import RenderedPage
from filing.usecase import closings, inputs
from filing.usecase.context import Context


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
    sheets = fields.closing_sheets(content)
    if not sheets and fields.is_outdated(content):
        raise conflict(
            "form_not_available",
            "古い版のツールで締めた決算なので、申告書の欄の値がありません。"
            "決算を締め直してから、取り込み直してください",
        )
    forms = fields.find_forms(sheets, year)
    if not forms:
        raise conflict(
            "form_not_available",
            f"{year} 年分の消費税の申告書の様式に、まだ対応していません",
        )
    given = Inputs.of(inputs.load(ctx, year))
    values = fields.build(content, sheets, given)
    pages: list[RenderedPage] = []
    missing: list[str] = []
    for form in forms:
        rendered = render(form, values)
        pages += rendered.pages
        missing += rendered.missing
    is_refund = fields.is_refund(tax)
    missing += missing_refund_account(given, is_refund=is_refund)
    return Return(
        year=year,
        is_trial=content.kind == "TRIAL",
        title=forms[0].title,
        forms=forms,
        rendered=Rendered(pages, missing),
        closing_form=fields.closing_form(tax),
        values=values,
        given=given,
        is_refund=is_refund,
        not_made=tuple(fields.not_made(content)),
    )


def check_complete(found: Return) -> None:
    """確定版に要る欄がそろっていること。"""
    if found.rendered.missing:
        raise unprocessable(
            "required_field_missing",
            "書類の必須の欄に値がありません。申告情報を入力してください",
            [(f"/{name}", "値がありません") for name in found.rendered.missing],
        )


def problem(ctx: Context, year: int) -> Problem | None:
    """申告書を作れない理由。作れるなら None。"""
    try:
        load(ctx, year)
    except Problem as error:
        return error
    return None
