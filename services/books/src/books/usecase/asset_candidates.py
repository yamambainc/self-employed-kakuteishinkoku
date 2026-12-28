"""経費にした買い物のうち、固定資産かもしれないもの。

少額の資産の境界額以上なら、固定資産として登録するかを、利用者が確かめる。
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

from pydantic import Field
from service_platform.api import Input, Output
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict
from sqlalchemy import ColumnElement, func, or_, select
from taxrules import AcquisitionDate, codes

from books.domain.chart import ACCOUNTS
from books.store import schema
from books.store.tax import DatabaseRules
from books.types.journal import EntryRef
from books.usecase import journal
from books.usecase.context import Context

# 機器などの購入がありうる経費。利用者が足した経費の科目も対象にする
REPORT_LINES: Final = ("SUPPLIES", "REPAIRS", "MISCELLANEOUS", "COMMUNICATION")
CODE: Final = "possible_fixed_asset"
TITLE: Final = "固定資産かもしれない、額の大きい経費です"


class AssetReviewInput(Input):
    """固定資産でないと確かめた記録。"""

    reason: str = Field(min_length=1, max_length=200)


class AssetCandidate(Output):
    entry: EntryRef
    entry_date: date
    description: str
    account_code: str
    account_name: str
    # 境界額と比べた額。税抜経理では、仮払消費税を除く
    amount: int
    # この額以上なら、固定資産かを確かめる
    limit_amount: int


class AssetCandidateList(Output):
    items: list[AssetCandidate]


@dataclass(frozen=True)
class _Filter:
    entry_ids: Sequence[str] | None = None
    year: int | None = None


def list_candidates(ctx: Context, year: int) -> AssetCandidateList:
    """まだ確かめていないもの。"""
    return AssetCandidateList(items=_find(ctx, _Filter(year=year)))


def of_entries(ctx: Context, entry_ids: Sequence[str]) -> list[AssetCandidate]:
    return _find(ctx, _Filter(entry_ids=entry_ids))


def _find(ctx: Context, target: _Filter) -> list[AssetCandidate]:
    x, a = schema.posted_line, schema.account
    f, k = schema.fixed_asset, schema.asset_review
    undone = schema.journal_entry.alias()
    own = [n.code for n in ACCOUNTS]
    where: list[ColumnElement[bool]] = [
        x.c.kind == "NORMAL",
        x.c.side == "DEBIT",
        or_(
            a.c.report_line.in_(REPORT_LINES),
            (a.c.report_line == "EXPENSE_EXTRA") & a.c.code.not_in(own),
        ),
        undone.c.id.is_(None),
        x.c.entry_id.not_in(select(k.c.entry_id)),
        x.c.entry_id.not_in(
            select(f.c.acquisition_entry_id).where(
                f.c.voided_at.is_(None), f.c.acquisition_entry_id.is_not(None)
            )
        ),
    ]
    if target.entry_ids is not None:
        where.append(x.c.entry_id.in_(target.entry_ids))
    if target.year is not None:
        where.append(x.c.year == target.year)
    rows = ctx.connection.execute(
        select(x, a.c.name.label("account_name"))
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
        .where(*where)
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ).all()
    private = _private_parts(ctx, {r.entry_id for r in rows})
    lines: dict[str, int] = defaultdict(int)
    for r in rows:
        lines[r.entry_id] += 1
    rules = DatabaseRules(ctx.connection)
    found = []
    for r in rows:
        day = date.fromisoformat(r.entry_date)
        limit = rules.find(codes.SMALL_ASSET_LIMIT, AcquisitionDate(day)).amount("EXPENSE")
        # 取得価額は、家事の分も含む全体の額で比べる
        amount = r.amount + (private[r.entry_id] if lines[r.entry_id] == 1 else 0)
        if amount >= limit:
            found.append(
                AssetCandidate(
                    entry=EntryRef(id=r.entry_id, entry_no=r.entry_no),
                    entry_date=day,
                    description=r.description,
                    account_code=r.account_code,
                    account_name=r.account_name,
                    amount=amount,
                    limit_amount=limit,
                )
            )
    return found


def _private_parts(ctx: Context, entry_ids: set[str]) -> dict[str, int]:
    """仕訳ごとの、事業主貸に分けた家事の分。"""
    x, a = schema.posted_line, schema.account
    found: dict[str, int] = defaultdict(int)
    for r in ctx.connection.execute(
        select(x.c.entry_id, func.sum(x.c.amount))
        .join(a, a.c.code == x.c.account_code)
        .where(x.c.entry_id.in_(entry_ids), a.c.system_role == "OWNER_DRAW", x.c.side == "DEBIT")
        .group_by(x.c.entry_id)
    ):
        found[r[0]] = r[1]
    return found


def review(ctx: Context, entry_id: str, data: AssetReviewInput) -> AssetCandidateList:
    """固定資産でないと確かめる。"""
    entry = journal.get_entry(ctx, entry_id)
    journal.open_year(ctx, entry.entry_date)
    if not of_entries(ctx, [entry_id]):
        raise conflict("asset_review_not_needed", "確かめる必要の無い仕訳か、確かめ済みです")
    record(ctx, entry_id, data)
    return list_candidates(ctx, entry.entry_date.year)


def record(ctx: Context, entry_id: str, data: AssetReviewInput) -> None:
    ctx.connection.execute(
        schema.asset_review.insert().values(
            id=new_id(),
            entry_id=entry_id,
            reason=data.reason,
            reviewed_at=now_utc(),
            actor=ctx.actor,
        )
    )


def keep(ctx: Context, before_id: str, after_id: str) -> None:
    """訂正しても、確かめた額と科目が同じなら、記録を引き継ぐ。"""
    k = schema.asset_review
    reason = ctx.connection.execute(select(k.c.reason).where(k.c.entry_id == before_id)).scalar()
    if reason is None:
        return
    x = schema.posted_line
    before, after = (
        {
            (r.account_code, r.amount)
            for r in ctx.connection.execute(
                select(x).where(x.c.entry_id == entry_id, x.c.side == "DEBIT")
            )
        }
        for entry_id in (before_id, after_id)
    )
    if before == after:
        record(ctx, after_id, AssetReviewInput(reason=reason))
