"""前年までの損失の登録と、残りの計算。"""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import ColumnElement, exists, func, select
from taxrules import TaxYear, codes

from filing.domain.income_tax import LossCarryover, LossKind, ReturnType
from filing.store import schema
from filing.store.tax import DatabaseRules
from filing.usecase import documents
from filing.usecase.context import Context
from filing.usecase.values import MAX_AMOUNT

Kind = Literal[
    "NET_LOSS",
    "VARIABLE_INCOME",
    "DISASTER_ASSET",
    "CASUALTY_LOSS",
    "LISTED_STOCK",
    "FUTURES",
]
# 繰り越せる年数を、純損失と同じ行で引く種類
_NET_KINDS = ("NET_LOSS", "VARIABLE_INCOME", "DISASTER_ASSET")


class LossInput(Input):
    origin_year: int = Field(ge=2000, le=2100)
    kind: Kind
    origin_return_type: Literal["BLUE", "WHITE"]
    amount: int = Field(ge=1, le=MAX_AMOUNT)


class RegisteredLoss(Output):
    id: str
    origin_year: int
    kind: Kind
    origin_return_type: Literal["BLUE", "WHITE"]
    amount: int
    source: Literal["CALCULATED", "ENTERED"]
    # 確定した年分で差し引いた残り
    remaining_amount: int
    # 差し引ける最後の年分
    last_year: int
    documents: list[documents.DocumentRef]


class LossList(Output):
    items: list[RegisteredLoss]


@dataclass(frozen=True)
class Loss:
    """計算に渡す損失と、それを持つ行。確定していない年分の計算から来たものは、行が無い。"""

    row_id: str | None
    value: LossCarryover


def list_losses(ctx: Context) -> LossList:
    x = schema.loss_carryover
    rows = ctx.connection.execute(
        select(x).where(x.c.voided_at.is_(None)).order_by(x.c.origin_year, x.c.kind)
    ).all()
    used = _used(ctx)
    files = documents.linked(ctx, [r.id for r in rows])
    return LossList(
        items=[
            RegisteredLoss(
                id=r.id,
                origin_year=r.origin_year,
                kind=r.kind,
                origin_return_type=r.origin_return_type,
                amount=r.amount,
                source=r.source,
                remaining_amount=r.amount - used.get(r.id, 0),
                last_year=r.origin_year + _years(ctx, r.kind, r.origin_year),
                documents=files[r.id],
            )
            for r in rows
        ]
    )


def _years(ctx: Context, kind: str, origin_year: int) -> int:
    """繰り越せる年数。税マスタに無い古い年分は、期限が切れている。"""
    rule = DatabaseRules(ctx.connection).find_optional(
        codes.LOSS_CARRYOVER_YEARS, TaxYear(origin_year)
    )
    return rule.amount("NET_LOSS" if kind in _NET_KINDS else kind) if rule else 0


def _used(ctx: Context, before: int | None = None) -> dict[str, int]:
    """損失ごとの、差し引いた額。before を指定すると、それより前の年分だけを数える。"""
    u = schema.loss_carryover_usage
    where: list[ColumnElement[bool]] = [u.c.voided_at.is_(None)]
    if before is not None:
        where.append(u.c.used_year < before)
    return {
        r.loss_carryover_id: r.amount
        for r in ctx.connection.execute(
            select(u.c.loss_carryover_id, func.sum(u.c.amount).label("amount"))
            .where(*where)
            .group_by(u.c.loss_carryover_id)
        )
    }


def registered(ctx: Context, year: int, since: int = 0) -> list[Loss]:
    """登録してある損失のうち、year より前に生じて残っているもの。"""
    x = schema.loss_carryover
    used = _used(ctx, year)
    return [
        Loss(
            r.id,
            LossCarryover(r.origin_year, LossKind(r.kind), ReturnType(r.origin_return_type), rest),
        )
        for r in ctx.connection.execute(
            select(x)
            .where(x.c.voided_at.is_(None), x.c.origin_year >= since, x.c.origin_year < year)
            .order_by(x.c.origin_year, x.c.kind)
        )
        if (rest := r.amount - used.get(r.id, 0)) > 0
    ]


def create(ctx: Context, data: LossInput) -> LossList:
    c, x, y = ctx.connection, schema.loss_carryover, schema.filing_year
    if data.kind == "NET_LOSS" and data.origin_return_type == "WHITE":
        raise unprocessable(
            "invalid_loss",
            "白色申告の年分の純損失は繰り越せません",
            [("/kind", "変動所得か、被災した事業用資産の損失だけを登録できます")],
        )
    if c.execute(
        select(exists().where(y.c.state == "FINALIZED", y.c.year >= data.origin_year))
    ).scalar():
        raise conflict(
            "filing_finalized",
            "この損失が生じた年分か、後の年分の申告が確定しています。先に確定を解除してください",
        )
    if c.execute(
        select(x.c.id).where(
            x.c.origin_year == data.origin_year, x.c.kind == data.kind, x.c.voided_at.is_(None)
        )
    ).first():
        raise conflict("loss_exists", "同じ年分の同じ種類の損失を登録済みです")
    loss_id = new_id()
    c.execute(
        x.insert().values(
            id=loss_id,
            source="ENTERED",
            created_at=now_utc(),
            actor=ctx.actor,
            **data.model_dump(),
        )
    )
    ctx.audit("loss_carryover", loss_id, "CREATE", None, data.model_dump())
    return list_losses(ctx)


def void(ctx: Context, loss_id: str) -> LossList:
    x = schema.loss_carryover
    found = ctx.connection.execute(
        select(x).where(x.c.id == loss_id, x.c.voided_at.is_(None))
    ).one_or_none()
    if found is None:
        raise not_found("繰越損失")
    if found.source == "CALCULATED" or _used(ctx).get(loss_id):
        raise conflict(
            "loss_in_use",
            "申告の計算で作ったか、確定した申告で差し引いた損失です。先に確定を解除してください",
        )
    documents.unlink_target(ctx, loss_id)
    ctx.connection.execute(x.update().where(x.c.id == loss_id).values(voided_at=now_utc()))
    ctx.audit("loss_carryover", loss_id, "VOID", None, None)
    return list_losses(ctx)
