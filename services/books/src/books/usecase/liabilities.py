"""未決済の負債。計上した仕訳行のうち、支払いがまだ済んでいない額。"""

from collections import defaultdict
from datetime import date

from service_platform.problems import unprocessable

from books.store import liabilities as store
from books.types.journal import EntryContent
from books.types.liabilities import OpenLiability
from books.usecase.context import Context


def open_liabilities(ctx: Context, *, until: date | None = None) -> list[OpenLiability]:
    """残りのある計上を、古い順に返す。"""
    return store.open_liabilities(ctx.connection, until=until)


def check(ctx: Context, data: EntryContent) -> None:
    """支払いの行が指す計上の行が、残りのある同じ科目の行であること。"""
    wanted: dict[str, int] = defaultdict(int)
    for line in data.lines:
        if line.settles_line_id:
            wanted[line.settles_line_id] += line.amount
    if not wanted:
        return
    found = {
        x.line_id: x
        for x in store.open_liabilities(ctx.connection, line_ids=wanted, until=data.entry_date)
    }
    errors = []
    for i, line in enumerate(data.lines):
        if line.settles_line_id is None:
            continue
        target = found.get(line.settles_line_id)
        if target is None or line.side != "DEBIT" or line.account_code != target.account_code:
            errors.append((f"/lines/{i}/settles_line_id", "支払いの残っている計上ではありません"))
        elif wanted[line.settles_line_id] > target.remaining_amount:
            errors.append(
                (f"/lines/{i}/amount", f"残りの {target.remaining_amount:,} 円までにしてください")
            )
    if errors:
        raise unprocessable(
            "invalid_settlement_line", "未払金などの支払いを確かめてください", errors
        )
