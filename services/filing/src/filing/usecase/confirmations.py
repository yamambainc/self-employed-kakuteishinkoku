"""利用者だけが判断できる条件への答え。"""

from typing import Final, Literal

from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import unprocessable
from sqlalchemy import exists, func, select

from filing.store import schema
from filing.usecase.context import Context
from filing.usecase.years import get_year, open_year

Code = Literal[
    "COPIED_SETTINGS",
    "UNSUPPORTED_INCOME",
    "UNSUPPORTED_TAX_CREDIT",
    "UNSUPPORTED_DEDUCTION",
    "UNSUPPORTED_LOSS",
    "ELECTRONIC_BOOKS_KEPT",
    "ELECTRONIC_BOOKS_NOTICE",
    "UNPAID_WITHHOLDING",
]
Answer = Literal["YES", "NO", "NONE", "EXISTS"]

QUESTIONS: Final[dict[Code, str]] = {
    "COPIED_SETTINGS": "前の年分から写した設定と申告情報を確かめましたか",
    "UNSUPPORTED_INCOME": "土地建物の譲渡、山林、退職の所得がありますか",
    "UNSUPPORTED_TAX_CREDIT": (
        "住宅ローン控除など、配当控除のほかの税額控除や、"
        "外貨建ての証券投資信託の配当控除を受けますか"
    ),
    "UNSUPPORTED_DEDUCTION": "国外に住む親族についての控除を受けますか",
    "UNSUPPORTED_LOSS": (
        "特定非常災害による繰越期間の延長か、純損失の繰戻しによる還付の請求がありますか"
    ),
    "ELECTRONIC_BOOKS_KEPT": "年の最初の記録から、電子帳簿の要件を満たして保存していますか",
    "ELECTRONIC_BOOKS_NOTICE": "電子帳簿の届出書を出しましたか。または、期限までに出しますか",
    "UNPAID_WITHHOLDING": "未納付の源泉徴収税額を、直した額で確かめましたか",
}


class Confirmation(Output):
    code: Code
    question: str
    answer: Answer | None
    # この答えだと、所得税の書類を出力できない
    is_blocking: bool


class ConfirmationList(Output):
    items: list[Confirmation]


class ConfirmationInput(Input):
    code: Code
    answer: Answer


def is_unsupported(code: Code) -> bool:
    return code.startswith("UNSUPPORTED")


def list_confirmations(ctx: Context, year: int, *, has_new_loss: bool = False) -> ConfirmationList:
    """has_new_loss は、その年分の計算で、翌年に繰り越す損失が生じたか。"""
    t = schema.filing_year_confirmation
    found = {
        r.code: r.answer
        for r in ctx.connection.execute(
            select(t.c.code, t.c.answer).where(t.c.year == year, t.c.invalidated_at.is_(None))
        )
    }
    return ConfirmationList(
        items=[
            Confirmation(
                code=code,
                question=QUESTIONS[code],
                answer=found.get(code),
                is_blocking=found.get(code) != ("NONE" if is_unsupported(code) else "YES"),
            )
            for code in _asked(ctx, year, has_new_loss=has_new_loss)
        ]
    )


def _asked(ctx: Context, year: int, *, has_new_loss: bool) -> list[Code]:
    """その年分で確かめること。"""
    settings = get_year(ctx, year).settings
    c, y, i, x = (
        ctx.connection,
        schema.filing_year,
        schema.filing_input,
        schema.loss_carryover,
    )

    def has_input(kind: str) -> bool:
        return bool(c.execute(select(exists().where(i.c.year == year, i.c.type == kind))).scalar())

    asked: list[Code] = []
    if c.execute(select(func.min(y.c.year))).scalar() != year:
        asked.append("COPIED_SETTINGS")
    asked += ["UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"]
    if has_input("FAMILY"):
        asked.append("UNSUPPORTED_DEDUCTION")
    has_loss = c.execute(
        select(exists().where(x.c.voided_at.is_(None), x.c.origin_year < year))
    ).scalar()
    if has_loss or has_new_loss:
        asked.append("UNSUPPORTED_LOSS")
    if settings.electronic_books != "NONE":
        asked += ["ELECTRONIC_BOOKS_KEPT", "ELECTRONIC_BOOKS_NOTICE"]
    if has_input("UNPAID_WITHHOLDING"):
        asked.append("UNPAID_WITHHOLDING")
    return asked


def confirm(ctx: Context, year: int, data: ConfirmationInput) -> ConfirmationList:
    open_year(ctx, year)
    allowed = ("NONE", "EXISTS") if is_unsupported(data.code) else ("YES", "NO")
    if data.answer not in allowed:
        raise unprocessable(
            "invalid_confirmation",
            "答えが正しくありません",
            [("/answer", f"{'、'.join(allowed)} のどちらかにしてください")],
        )
    invalidate(ctx, year, {data.code})
    ctx.connection.execute(
        schema.filing_year_confirmation.insert().values(
            id=new_id(),
            year=year,
            code=data.code,
            answer=data.answer,
            confirmed_at=now_utc(),
            actor=ctx.actor,
        )
    )
    return list_confirmations(ctx, year)


def invalidate(ctx: Context, year: int, codes: set[Code]) -> list[str]:
    """答えを未回答に戻し、戻したものを返す。"""
    t = schema.filing_year_confirmation
    where = (t.c.year == year, t.c.code.in_(codes), t.c.invalidated_at.is_(None))
    found = list(ctx.connection.execute(select(t.c.code).where(*where)).scalars())
    ctx.connection.execute(t.update().where(*where).values(invalidated_at=now_utc()))
    return sorted(found)
