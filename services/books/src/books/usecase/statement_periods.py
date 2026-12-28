"""取込元ごとの、明細のそろい方。足りない期間と、年分の終わりの残高。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from books.domain.coverage import (
    Coverage,
    balance_after,
    before_first,
    bridged,
    disconnected,
    missing_periods,
    outside,
)
from books.domain.coverage import Period as Gap
from books.domain.statement import Nature
from books.store import sources as store
from books.types.sources import Period, StatementGap
from books.usecase.context import Context
from books.usecase.years import first_book_day


def periods(found: Sequence[Gap]) -> list[Period]:
    return [Period(start=p.start, end=p.end) for p in found]


def missing(ctx: Context, source: store.StoredSource, end: date) -> list[Gap]:
    """取引を作り始める日から end までの、明細の無い期間。"""
    starts = [d for d in (source.booking_started_on, source.opened_on) if d]
    covered = [*_connected(ctx, source), *_confirmed(ctx, source.id)]
    return missing_periods(covered, max(starts, default=None), end)


def _connected(ctx: Context, source: store.StoredSource) -> list[Coverage]:
    """取り込んだ期間と、残高のつながりから、明細が無かったと分かる期間。"""
    found = store.coverages(ctx.connection, source.id)
    if not found or source.booking_started_on is None:
        return found
    start = max(source.booking_started_on, source.opened_on or date.min)
    is_from_books = source.booking_started_on == first_book_day(ctx)
    before = (
        before_first(found, start, store.opening_amount(ctx.connection, source.ledger_account_code))
        # 帳簿の途中から取引を作るカードでは、期首残高と比べられない
        if is_from_books
        else []
    )
    return [*bridged(found), *before]


def _confirmations(ctx: Context, source_id: str) -> list[Coverage]:
    return [
        Coverage(x.covered_from, x.as_of, x.as_of + timedelta(days=1), None)
        for x in store.confirmations(ctx.connection, source_id)
    ]


def _confirmed(ctx: Context, source_id: str) -> list[Coverage]:
    """残高の確認は、その期間の明細をすべて取り込んだことの確認も兼ねる。

    確かめた後に取り込んだ明細で、前後の残高が違うと分かった間には使わない。
    """
    broken = disconnected(store.coverages(ctx.connection, source_id))
    return [part for x in _confirmations(ctx, source_id) for part in outside(x, broken)]


@dataclass(frozen=True)
class YearEnd:
    """年分の終わりの、明細のそろい方と残高。残高は、借方を正とする。"""

    source_id: str
    name: str
    account_code: str
    # 残高を比べる日
    day: date
    gaps: list[StatementGap]
    # 明細の残高か、利用者が確かめた残高。どちらも無ければ空
    statement_amount: int | None


def year_ends(ctx: Context, year: int, signs: Mapping[str, int]) -> list[YearEnd]:
    """口座とカードごとの、年分の終わりの状態。signs は、科目の残高がふつう出る側。"""
    c = ctx.connection
    found = []
    for source in store.registered(c):
        if source.nature != Nature.LEDGER:
            continue
        # 口座とカードには、必ず科目と、取引を作り始める日がある
        assert source.ledger_account_code is not None
        assert source.booking_started_on is not None
        sign = signs[source.ledger_account_code]
        start = max(
            date(year, 1, 1),
            source.booking_started_on,
            source.opened_on or date.min,
        )
        end = min(date(year, 12, 31), source.closed_on or date.max)
        if start > end:
            continue
        covered = _connected(ctx, source)
        amount = balance_after(end, covered, store.daily_totals(c, source.id))
        if amount is None:
            # 同じ日の確認が複数あれば、最後に確かめた額を使う
            confirmed = [x for x in store.confirmations(c, source.id) if x.as_of == end]
            if confirmed:
                amount = max(confirmed, key=lambda x: (x.confirmed_at, x.id)).amount * sign
        found.append(
            YearEnd(
                source_id=source.id,
                name=source.name,
                account_code=source.ledger_account_code,
                day=end,
                gaps=[
                    _gap(ctx, source, p, covered, sign)
                    for p in missing_periods([*covered, *_confirmed(ctx, source.id)], start, end)
                ],
                statement_amount=amount,
            )
        )
    return found


def _gap(
    ctx: Context,
    source: store.StoredSource,
    period: tuple[date, date],
    covered: Sequence[Coverage],
    sign: int,
) -> StatementGap:
    """足りない期間の、直し方。前後の残高が分かれば添える。"""
    start, end = period
    confirmations = _confirmations(ctx, source.id)
    after = next(
        (c.opening_amount for c in covered if c.period_from == end + timedelta(days=1)), None
    )
    has_later = any(c.period_from > end for c in covered)
    confirm = None
    can_confirm = True
    if not covered:
        message = "明細のファイルを取り込んでください"
    elif not has_later:
        message = "この後の明細がありません。明細を取り込むか、残高を確かめてください"
        # 最後のファイルは、最後の日の途中までの内容のことがある。その日の明細も含む残高を使う
        last = max(covered, key=lambda c: c.period_to).closing_amount
        if last is not None:
            confirm = last * sign
            message = (
                "この後の明細がありません。取引があったなら、明細を取り込んでください。"
                "無かったなら、そのことを確かめてください"
            )
    elif not any(c.period_from < start for c in covered):
        message = "明細のファイルを取り込んでください"
        if after is not None:
            opening = store.opening_amount(ctx.connection, source.ledger_account_code)
            message = (
                f"期首残高は {opening * sign:,} 円、最初の明細の前の残高は {after * sign:,} 円で、"
                "違います。この期間の明細を取り込むか、期首残高を直してください"
            )
    else:
        message = "この期間の明細を取り込んでください"
        # 抜けた間は年をまたぐことがあるので、年分で区切る前の、前後のファイルの残高を比べる
        before = max((c for c in covered if c.period_from < start), key=lambda c: c.period_to)
        later = min((c for c in covered if c.period_from > end), key=lambda c: c.period_from)
        closing, reopened = before.closing_amount, later.opening_amount
        if closing is not None and reopened is not None and closing != reopened:
            can_confirm = False
            message = (
                f"前の残高 {closing * sign:,} 円と、{later.period_from} からの明細の前の残高 "
                f"{reopened * sign:,} 円が違います。" + message
            )
            if any(c.period_from <= end and start <= c.period_to for c in confirmations):
                message = "残高を確かめた期間ですが、" + message
    return StatementGap(
        source_id=source.id,
        source_name=source.name,
        start=start,
        end=end,
        message=message,
        confirm_amount=confirm,
        can_confirm=can_confirm,
    )
