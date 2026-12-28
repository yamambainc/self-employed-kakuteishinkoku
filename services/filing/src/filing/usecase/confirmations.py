"""利用者だけが判断できる条件への答え。"""

from typing import Final

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import unprocessable

from filing.store import confirmations as store
from filing.store import inputs, losses
from filing.types.confirmations import Code, Confirmation, ConfirmationInput, ConfirmationList
from filing.usecase.context import Context
from filing.usecase.years import get_year, list_years, open_year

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


def is_unsupported(code: Code) -> bool:
    return code.startswith("UNSUPPORTED")


def list_confirmations(ctx: Context, year: int, *, has_new_loss: bool = False) -> ConfirmationList:
    """has_new_loss は、その年分の計算で、翌年に繰り越す損失が生じたか。"""
    found = store.answers(ctx.connection, year)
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
    types = {x.type for x in inputs.registered(ctx.connection, year)}
    has_loss = any(x.origin_year < year for x in losses.registered(ctx.connection))
    asked: list[Code] = []
    if any(y.year < year for y in list_years(ctx).items):
        asked.append("COPIED_SETTINGS")
    asked += ["UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT"]
    if "FAMILY" in types:
        asked.append("UNSUPPORTED_DEDUCTION")
    if has_loss or has_new_loss:
        asked.append("UNSUPPORTED_LOSS")
    if settings.electronic_books != "NONE":
        asked += ["ELECTRONIC_BOOKS_KEPT", "ELECTRONIC_BOOKS_NOTICE"]
    if "UNPAID_WITHHOLDING" in types:
        asked.append("UNPAID_WITHHOLDING")
    return asked


def confirm(ctx: Context, year: int, data: ConfirmationInput) -> None:
    open_year(ctx, year)
    allowed = ("NONE", "EXISTS") if is_unsupported(data.code) else ("YES", "NO")
    if data.answer not in allowed:
        raise unprocessable(
            "invalid_confirmation",
            "答えが正しくありません",
            [("/answer", f"{'、'.join(allowed)} のどちらかにしてください")],
        )
    invalidate(ctx, year, {data.code})
    store.insert(
        ctx.connection,
        new_id(),
        year,
        data.code,
        data.answer,
        confirmed_at=now_utc(),
        actor=ctx.actor,
    )


def invalidate(ctx: Context, year: int, codes: set[Code]) -> list[Code]:
    """答えを未回答に戻し、戻したものを返す。"""
    return sorted(store.invalidate(ctx.connection, year, codes, invalidated_at=now_utc()))
