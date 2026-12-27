"""申告情報の登録、変更、取り消し。"""

import json
from collections import defaultdict
from typing import Any

import closing_contract as contract
from pydantic import TypeAdapter
from service_platform.api import Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import Row, select

from filing.store import schema
from filing.usecase import closings, confirmations, documents
from filing.usecase.context import Context
from filing.usecase.input_types import (
    SINGLE_DEDUCTIONS,
    DeductionInput,
    FilingInput,
    OtherIncomeInput,
    RefundAccount,
    SourceAsset,
    TaxpayerInput,
    UnpaidWithholdingInput,
)
from filing.usecase.years import get_year, open_year

_ADAPTER: TypeAdapter[FilingInput] = TypeAdapter(FilingInput)


class RegisteredInput(Output):
    id: str
    input: FilingInput
    documents: list[documents.DocumentRef]


class DisposalSuggestion(Output):
    """決算の固定資産の売却から作る、譲渡所得の案。"""

    input: OtherIncomeInput
    # 登録した後に、決算の売却が変わったか、無くなった
    changed_input_id: str | None


class ClosingWithholding(Output):
    """決算の、源泉徴収された支払者ごとの額。"""

    partner_ref: str
    partner_name: str
    revenue_amount: int
    withheld_amount: int
    unpaid_amount: int


class InputList(Output):
    items: list[RegisteredInput]
    suggestions: list[DisposalSuggestion]
    # 元の売却が、今の決算に無い譲渡所得
    outdated_input_ids: list[str]
    withholdings: list[ClosingWithholding]


def list_inputs(ctx: Context, year: int) -> InputList:
    get_year(ctx, year)
    rows = _rows(ctx, year)
    linked = documents.linked(ctx, [r.id for r in rows])
    items = [
        RegisteredInput(id=r.id, input=parse(r.content_json), documents=linked[r.id]) for r in rows
    ]
    found = closings.active(ctx, year)
    content = found[1] if found else None
    suggestions, outdated = _suggest(items, content)
    return InputList(
        items=items,
        suggestions=suggestions,
        outdated_input_ids=outdated,
        withholdings=[
            ClosingWithholding(
                partner_ref=w.partner_ref,
                partner_name=w.partner.name,
                revenue_amount=w.revenue_amount,
                withheld_amount=w.withheld_amount,
                unpaid_amount=w.unreceived_amount,
            )
            for w in (content.withholdings if content else [])
        ],
    )


def load(ctx: Context, year: int) -> list[tuple[str, FilingInput]]:
    return [(r.id, parse(r.content_json)) for r in _rows(ctx, year)]


def parse(content: str) -> FilingInput:
    return _ADAPTER.validate_json(content)


def _rows(ctx: Context, year: int) -> list[Row[Any]]:
    i = schema.filing_input
    return list(ctx.connection.execute(select(i).where(i.c.year == year).order_by(i.c.id)))


def _suggest(
    items: list[RegisteredInput], content: contract.ClosingContent | None
) -> tuple[list[DisposalSuggestion], list[str]]:
    """登録していない売却の案と、今の決算と合わなくなった登録。"""
    if content is None:
        return [], []
    registered = {
        r.id: r.input.source_asset
        for r in items
        if isinstance(r.input, OtherIncomeInput) and r.input.source_asset
    }
    unmatched = dict(registered)
    found = []
    for x in content.asset_disposals:
        asset = SourceAsset(
            name=x.name,
            disposed_on=x.disposed_on,
            proceeds_amount=x.proceeds_amount,
            book_amount=x.book_amount,
            expense_amount=x.expense_amount,
        )
        same = next((i for i, a in unmatched.items() if a == asset), None)
        if same:
            del unmatched[same]
            continue
        # 5 年以下かは、取得した日から売った日までで判定する
        years = x.disposed_on.year - x.acquired_on.year
        is_long = (years, x.disposed_on.month, x.disposed_on.day) > (
            5,
            x.acquired_on.month,
            x.acquired_on.day,
        )
        found.append(
            (
                asset,
                OtherIncomeInput(
                    kind="TRANSFER",
                    description=x.name,
                    revenue_amount=x.proceeds_amount,
                    expense_amount=x.book_amount + x.expense_amount,
                    term="LONG" if is_long else "SHORT",
                    source_asset=asset,
                ),
            )
        )
    suggestions = []
    for asset, made in found:
        changed = next((i for i, a in unmatched.items() if a.name == asset.name), None)
        suggestions.append(DisposalSuggestion(input=made, changed_input_id=changed))
    return suggestions, list(unmatched)


def create(ctx: Context, year: int, data: FilingInput) -> InputList:
    open_year(ctx, year)
    _check(ctx, year, data, None)
    input_id = new_id()
    values = _values(data)
    ctx.connection.execute(
        schema.filing_input.insert().values(
            id=input_id, year=year, created_at=now_utc(), actor=ctx.actor, **values
        )
    )
    ctx.audit("filing_input", input_id, "CREATE", None, values)
    _changed(ctx, year, data)
    return list_inputs(ctx, year)


def replace(ctx: Context, year: int, input_id: str, data: FilingInput) -> InputList:
    open_year(ctx, year)
    before = _row(ctx, year, input_id)
    if before.type != data.type:
        raise unprocessable(
            "invalid_input", "種類は変えられません", [("/type", "登録し直してください")]
        )
    _check(ctx, year, data, input_id)
    i, values = schema.filing_input, _values(data)
    ctx.connection.execute(i.update().where(i.c.id == input_id).values(**values))
    ctx.audit("filing_input", input_id, "UPDATE", {n: before._mapping[n] for n in values}, values)
    _changed(ctx, year, data)
    return list_inputs(ctx, year)


def delete(ctx: Context, year: int, input_id: str) -> InputList:
    open_year(ctx, year)
    before = _row(ctx, year, input_id)
    documents.unlink_target(ctx, input_id)
    i = schema.filing_input
    ctx.connection.execute(i.delete().where(i.c.id == input_id))
    ctx.audit(
        "filing_input",
        input_id,
        "VOID",
        {"type": before.type, "content_json": before.content_json},
        None,
    )
    _changed(ctx, year, parse(before.content_json))
    return list_inputs(ctx, year)


def _values(data: FilingInput) -> dict[str, str]:
    return {
        "type": data.type,
        "content_json": json.dumps(data.model_dump(mode="json"), ensure_ascii=False),
    }


def _row(ctx: Context, year: int, input_id: str) -> Row[Any]:
    i = schema.filing_input
    found = ctx.connection.execute(
        select(i).where(i.c.id == input_id, i.c.year == year)
    ).one_or_none()
    if found is None:
        raise not_found("申告情報")
    return found


def _changed(ctx: Context, year: int, data: FilingInput) -> None:
    """未納付の額を変えたら、確かめ直してもらう。"""
    if isinstance(data, UnpaidWithholdingInput):
        confirmations.invalidate(ctx, year, {"UNPAID_WITHHOLDING"})


def _check(ctx: Context, year: int, data: FilingInput, input_id: str | None) -> None:
    """ほかの登録や設定と、食い違わないこと。"""
    others: dict[str, list[FilingInput]] = defaultdict(list)
    for other_id, other in load(ctx, year):
        if other_id != input_id:
            others[other.type].append(other)
    if data.type in schema.SINGLE_TYPES and others[data.type]:
        raise conflict("input_exists", "登録済みです。登録した内容を直してください")
    match data:
        case TaxpayerInput(refund_account=RefundAccount(is_postal=True, postal_symbol=None)):
            # 書類には、振込用の店名と口座番号ではなく、通帳の記号と番号を書く
            raise _invalid(
                "refund_account/postal_symbol", "ゆうちょ銀行は、通帳の記号と番号を入力してください"
            )
        case OtherIncomeInput():
            if data.kind not in get_year(ctx, year).settings.income_kinds:
                raise unprocessable(
                    "income_kind_not_selected",
                    "先に、設定でこの種類の所得を選んでください",
                    [("/kind", "選んでいない種類です")],
                )
            if data.unpaid_withheld_amount > data.withheld_amount:
                raise _invalid("unpaid_withheld_amount", "源泉徴収税額より多い額です")
        case DeductionInput():
            kinds = {o.kind for o in others["DEDUCTION"] if isinstance(o, DeductionInput)}
            if data.kind in SINGLE_DEDUCTIONS and data.kind in kinds:
                raise conflict(
                    "input_exists", "同じ種類の控除を登録済みです。1 行にまとめてください"
                )
            if {data.kind, *kinds} >= {"SINGLE_PARENT", "WIDOW"}:
                raise _invalid("kind", "寡婦控除とひとり親控除は、どちらか 1 つだけを受けられます")
        case UnpaidWithholdingInput():
            found = closings.active(ctx, year)
            limits = {
                w.partner_ref: w.unreceived_amount for w in (found[1].withholdings if found else [])
            }
            if data.partner_ref not in limits:
                raise _invalid("partner_ref", "取り込んだ決算に無い支払者です")
            if data.remaining_amount > limits[data.partner_ref]:
                raise _invalid("remaining_amount", "決算の未納付の額より多い額です")
            if any(
                isinstance(o, UnpaidWithholdingInput) and o.partner_ref == data.partner_ref
                for o in others["UNPAID_WITHHOLDING"]
            ):
                raise conflict("input_exists", "この支払者の未納付の額は、登録済みです")
        case _:
            pass


def _invalid(field: str, message: str) -> Exception:
    return unprocessable(
        "invalid_input", "入力した内容を確かめてください", [(f"/{field}", message)]
    )
