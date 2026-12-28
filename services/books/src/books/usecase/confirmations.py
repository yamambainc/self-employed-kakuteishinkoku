"""利用者だけが判断できる条件への答え。"""

from typing import Final, Literal

from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import unprocessable
from sqlalchemy import select

from books.store import schema
from books.types.years import FiscalYear, Settings
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed

Code = Literal[
    "COPIED_SETTINGS",
    "PRIOR_TAXABLE_PERIOD",
    "OTHER_TAXABLE_SALES",
    "BLUE_RETURN_APPROVAL",
    "CONSUMPTION_TAX_NOTICE",
]
Answer = Literal["YES", "NO", "NONE", "EXISTS"]

QUESTIONS: Final[dict[Code, str]] = {
    "COPIED_SETTINGS": "前の年分から写した設定を確かめましたか",
    "BLUE_RETURN_APPROVAL": "青色申告の承認を受けていますか",
    "CONSUMPTION_TAX_NOTICE": "消費税の設定は、届出やインボイスの登録と合っていますか",
    "OTHER_TAXABLE_SALES": "帳簿に無い課税売上げ（事務所や駐車場の賃貸など）がありますか",
    "PRIOR_TAXABLE_PERIOD": "この帳簿より前に、消費税の課税事業者だった期間がありますか",
}
# 答えが NO なら、設定か届出を直すまで締められないもの
MUST_BE_YES: Final = ("COPIED_SETTINGS", "BLUE_RETURN_APPROVAL", "CONSUMPTION_TAX_NOTICE")
# 設定の項目を変えたときに、未回答に戻す確認
_AFFECTED: Final[dict[str, Code]] = {
    "return_type": "BLUE_RETURN_APPROVAL",
    "consumption_tax_method": "CONSUMPTION_TAX_NOTICE",
    "consumption_tax_special_code": "CONSUMPTION_TAX_NOTICE",
    "taxable_from": "CONSUMPTION_TAX_NOTICE",
    "invoice_registration_no": "CONSUMPTION_TAX_NOTICE",
    "invoice_registered_on": "CONSUMPTION_TAX_NOTICE",
}


class Confirmation(Output):
    code: Code
    question: str
    answer: Answer | None
    confirmed_at: str | None
    # 締めるために、答えが要るか
    is_required: bool


class ConfirmationList(Output):
    items: list[Confirmation]


class ConfirmationInput(Input):
    code: Code
    answer: Answer


def list_confirmations(ctx: Context, year: int) -> ConfirmationList:
    t = schema.fiscal_year_confirmation
    found = {
        r.code: r
        for r in ctx.connection.execute(
            select(t).where(t.c.year == year, t.c.invalidated_at.is_(None))
        )
    }
    fiscal_year = get_year(ctx, year)
    is_taxable = fiscal_year.settings.consumption_tax_method != "EXEMPT"
    return ConfirmationList(
        items=[
            Confirmation(
                code=code,
                question=QUESTIONS[code],
                answer=found[code].answer if code in found else None,
                confirmed_at=found[code].confirmed_at if code in found else None,
                # 課税事業者の年分では、答えが無いと消費税を計算できない
                is_required=code != "OTHER_TAXABLE_SALES" or is_taxable,
            )
            for code in _asked(fiscal_year)
        ]
    )


def _asked(year: FiscalYear) -> list[Code]:
    """その年分で確かめること。"""
    skipped: set[Code] = set()
    if year.is_first:
        skipped.add("COPIED_SETTINGS")
    else:
        skipped.add("PRIOR_TAXABLE_PERIOD")
    if year.settings.return_type != "BLUE":
        skipped.add("BLUE_RETURN_APPROVAL")
    return [code for code in QUESTIONS if code not in skipped]


def confirm(ctx: Context, year: int, data: ConfirmationInput) -> ConfirmationList:
    fiscal_year = get_year(ctx, year)
    if fiscal_year.state == "CLOSED":
        raise year_closed(year)
    allowed = ("NONE", "EXISTS") if data.code == "OTHER_TAXABLE_SALES" else ("YES", "NO")
    if data.code not in _asked(fiscal_year) or data.answer not in allowed:
        raise unprocessable(
            "invalid_confirmation",
            "この年分で確かめることではないか、答えが正しくありません",
            [("/answer", f"{'、'.join(allowed)} のどれかにしてください")],
        )
    _invalidate(ctx, year, {data.code})
    ctx.connection.execute(
        schema.fiscal_year_confirmation.insert().values(
            id=new_id(),
            year=year,
            code=data.code,
            answer=data.answer,
            confirmed_at=now_utc(),
            actor=ctx.actor,
        )
    )
    return list_confirmations(ctx, year)


def settings_changed(ctx: Context, year: int, before: Settings, after: Settings) -> None:
    """確認の対象にした設定が変わったら、もう一度確かめてもらう。"""
    _invalidate(
        ctx,
        year,
        {code for name, code in _AFFECTED.items() if getattr(before, name) != getattr(after, name)},
    )


def _invalidate(ctx: Context, year: int, codes: set[Code]) -> None:
    t = schema.fiscal_year_confirmation
    ctx.connection.execute(
        t.update()
        .where(t.c.year == year, t.c.code.in_(codes), t.c.invalidated_at.is_(None))
        .values(invalidated_at=now_utc())
    )


def answer(ctx: Context, year: int, code: Code) -> Answer | None:
    return next((x.answer for x in list_confirmations(ctx, year).items if x.code == code), None)
