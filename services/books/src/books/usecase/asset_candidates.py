"""経費にした買い物のうち、固定資産かもしれないもの。

少額の資産の境界額以上なら、固定資産として登録するかを、利用者が確かめる。
"""

from collections import Counter
from collections.abc import Sequence
from typing import Final

from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import conflict
from taxrules import AcquisitionDate, codes

from books.domain.apportionment import business_share
from books.domain.chart import ACCOUNTS, PURCHASE_OUT
from books.store import asset_candidates as store
from books.store.tax import DatabaseRules
from books.types.asset_candidates import (
    AssetCandidate,
    AssetCandidateList,
    AssetEntry,
    AssetEntryInput,
    AssetEntryLine,
    AssetReviewInput,
)
from books.types.journal import EntryRef
from books.usecase import accounts, journal
from books.usecase.context import Context

# 機器などの購入がありうる経費。利用者が足した経費の科目も対象にする
REPORT_LINES: Final = ("SUPPLIES", "REPAIRS", "MISCELLANEOUS", "COMMUNICATION")
CODE: Final = "possible_fixed_asset"
# 固定資産として登録するときの、初めの科目
ASSET_ACCOUNT: Final = "tools"
TITLE: Final = "固定資産かもしれない、額の大きい経費です"


def list_candidates(ctx: Context, year: int) -> AssetCandidateList:
    """まだ確かめていないもの。"""
    return AssetCandidateList(items=_find(ctx, year=year))


def of_entries(ctx: Context, entry_ids: Sequence[str]) -> list[AssetCandidate]:
    return _find(ctx, entry_ids=entry_ids)


def _find(
    ctx: Context, *, year: int | None = None, entry_ids: Sequence[str] | None = None
) -> list[AssetCandidate]:
    lines = store.unreviewed_expenses(
        ctx.connection,
        report_lines=REPORT_LINES,
        except_codes=[a.code for a in ACCOUNTS],
        year=year,
        entry_ids=entry_ids,
    )
    private = store.private_parts(ctx.connection, {x.entry_id for x in lines})
    counts = Counter(x.entry_id for x in lines)
    rules = DatabaseRules(ctx.connection)
    found = []
    for x in lines:
        limit = rules.find(codes.SMALL_ASSET_LIMIT, AcquisitionDate(x.entry_date)).amount("EXPENSE")
        # 取得価額は、家事の分も含む全体の額で比べる
        amount = x.amount + (private[x.entry_id] if counts[x.entry_id] == 1 else 0)
        if amount >= limit:
            found.append(
                AssetCandidate(
                    entry=EntryRef(id=x.entry_id, entry_no=x.entry_no),
                    entry_date=x.entry_date,
                    description=x.description,
                    account_code=x.account_code,
                    account_name=x.account_name,
                    amount=amount,
                    limit_amount=limit,
                )
            )
    return found


def to_asset(ctx: Context, data: AssetEntryInput) -> AssetEntry:
    """経費の行を固定資産の科目にする。家事の分も資産に入れ、消費税の対象から除く。"""
    owner_draw = accounts.role_account(ctx, "OWNER_DRAW").code
    lines = []
    business = private = 0
    for x in data.entry.lines:
        account, category = x.account_code, x.tax_category_code
        if x.side == "DEBIT" and account in data.account_codes:
            business += x.amount
            account = ASSET_ACCOUNT
        elif x.side == "DEBIT" and account == owner_draw:
            private += x.amount
            account, category = ASSET_ACCOUNT, PURCHASE_OUT
        lines.append(AssetEntryLine(account_code=account, tax_category_code=category))
    return AssetEntry(lines=lines, business_share=business_share(business, private))


def review(ctx: Context, entry_id: str, data: AssetReviewInput) -> AssetCandidateList:
    """固定資産でないと確かめる。"""
    entry = journal.get_entry(ctx, entry_id)
    journal.open_year(ctx, entry.entry_date)
    if not of_entries(ctx, [entry_id]):
        raise conflict("asset_review_not_needed", "確かめる必要の無い仕訳か、確かめ済みです")
    record(ctx, entry_id, data)
    return list_candidates(ctx, entry.entry_date.year)


def record(ctx: Context, entry_id: str, data: AssetReviewInput) -> None:
    store.insert_review(
        ctx.connection,
        new_id(),
        entry_id,
        reason=data.reason,
        reviewed_at=now_utc(),
        actor=ctx.actor,
    )


def keep(ctx: Context, before_id: str, after_id: str) -> None:
    """訂正しても、確かめた額と科目が同じなら、記録を引き継ぐ。"""
    c = ctx.connection
    reason = store.review_reason(c, before_id)
    if reason is None:
        return
    if store.debits(c, before_id) == store.debits(c, after_id):
        record(ctx, after_id, AssetReviewInput(reason=reason))
