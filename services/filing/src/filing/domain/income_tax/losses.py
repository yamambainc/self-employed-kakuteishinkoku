"""繰越損失を差し引く計算と、翌年に繰り越す損失。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from taxrules import codes

from filing.domain.income_tax.context import Context
from filing.domain.income_tax.errors import InputError
from filing.domain.income_tax.inputs import LossCarryover, LossKind, ReturnInput, ReturnType
from filing.domain.income_tax.other_income import IncomeStage
from filing.domain.income_tax.result import AfterCarryover, CarryoverUse, Separate

NET_LOSSES = (LossKind.NET_LOSS, LossKind.VARIABLE_INCOME, LossKind.DISASTER_ASSET)
"""総所得金額だけから差し引く損失。同じ年の中の順番でもある。"""

FORM_LOSSES = (*NET_LOSSES, LossKind.CASUALTY_LOSS)
"""第四表で繰り越す損失。"""


@dataclass
class _Remaining:
    """差し引いた後の所得。分離課税は、雑損失と所得控除を引く順に並べる。"""

    comprehensive: int
    listed_dividend: int
    general_stock: int
    listed_stock: int
    futures: int

    def take(self, names: Iterable[str], amount: int) -> int:
        used = 0
        for name in names:
            part = min(amount - used, getattr(self, name))
            setattr(self, name, getattr(self, name) - part)
            used += part
        return used

    def separate(self) -> Separate:
        return Separate(self.general_stock, self.listed_stock, self.listed_dividend, self.futures)


SEPARATE_ORDER = ("listed_dividend", "general_stock", "listed_stock", "futures")

_TARGETS = {
    LossKind.NET_LOSS: ("comprehensive",),
    LossKind.VARIABLE_INCOME: ("comprehensive",),
    LossKind.DISASTER_ASSET: ("comprehensive",),
    LossKind.CASUALTY_LOSS: ("comprehensive", *SEPARATE_ORDER),
    LossKind.LISTED_STOCK: ("listed_stock", "listed_dividend"),
    LossKind.FUTURES: ("futures",),
}


def apply_carryovers(ctx: Context, data: ReturnInput, stage: IncomeStage) -> AfterCarryover:
    _check(data)
    incomes = stage.incomes
    rest = _Remaining(
        comprehensive=stage.netting.total,
        listed_dividend=incomes.listed_dividend,
        general_stock=incomes.general_stock,
        listed_stock=incomes.listed_stock,
        futures=incomes.futures,
    )
    kinds = list(LossKind)
    # 株式と先物の損失は、その所得の計算の中で差し引く。純損失と雑損失は、その後で古い年から差し引く
    order = sorted(
        range(len(data.carryovers)),
        key=lambda i: (
            data.carryovers[i].kind in FORM_LOSSES,
            data.carryovers[i].origin_year,
            kinds.index(data.carryovers[i].kind),
        ),
    )
    uses: dict[int, CarryoverUse] = {}
    for i in order:
        uses[i] = _use(ctx, data.carryovers[i], rest)
    return AfterCarryover(
        comprehensive=rest.comprehensive,
        separate=rest.separate(),
        uses=tuple(uses[i] for i in range(len(data.carryovers))),
        deducted_from_comprehensive=stage.netting.total - rest.comprehensive,
    )


def _use(ctx: Context, loss: LossCarryover, rest: _Remaining) -> CarryoverUse:
    key = LossKind.NET_LOSS if loss.kind in NET_LOSSES else loss.kind
    # 値の無い年分は、対象の最も古い年分より前なので、期限が切れている
    rule = ctx.rule_optional(codes.LOSS_CARRYOVER_YEARS, loss.origin_year)
    years = rule.amount(key.value) if rule else 0
    passed = ctx.year - loss.origin_year
    if rule is None or passed > years:
        return CarryoverUse(loss, used=0, remaining=0, expired=True)
    used = ctx.step(
        "繰越損失を差し引く（損失が生じた年から毎年、確定申告をしている前提）",
        {"生じた年分": loss.origin_year, "種類": loss.kind.value, "残っている損失": loss.amount},
        rest.take(_TARGETS[loss.kind], loss.amount),
        rule.reference(rule.row(key.value)),
    )
    remaining = loss.amount - used
    return CarryoverUse(loss, used, remaining if passed < years else 0, expired=False)


def _check(data: ReturnInput) -> None:
    seen = set()
    for loss in data.carryovers:
        if loss.origin_year >= data.year:
            raise InputError("loss_carryover", "損失の生じた年分が、申告する年分より前でない")
        if loss.kind is LossKind.NET_LOSS and loss.origin_return_type is ReturnType.WHITE:
            raise InputError("loss_carryover", "白色申告の年分の純損失は繰り越せない")
        if (key := (loss.origin_year, loss.kind)) in seen:
            raise InputError("loss_carryover", "同じ年分の同じ種類の損失が 2 つある")
        seen.add(key)


def new_losses(
    ctx: Context, data: ReturnInput, stage: IncomeStage, casualty_excess: int
) -> tuple[LossCarryover, ...]:
    """この年分に生じて、翌年に繰り越す損失。

    白色申告の純損失のうち、変動所得と被災事業用資産の損失は、入力からは区別できないので含めない。
    """
    blue = data.closing.return_type is ReturnType.BLUE
    amounts = {
        LossKind.NET_LOSS: stage.netting.net_loss if blue else 0,
        LossKind.CASUALTY_LOSS: casualty_excess,
        LossKind.LISTED_STOCK: stage.listed_loss,
        LossKind.FUTURES: stage.futures_loss,
    }
    found = []
    for kind, amount in amounts.items():
        if amount:
            ctx.step("翌年に繰り越す本年分の損失", {"種類": kind.value}, amount)
            found.append(LossCarryover(data.year, kind, data.closing.return_type, amount))
    return tuple(found)
