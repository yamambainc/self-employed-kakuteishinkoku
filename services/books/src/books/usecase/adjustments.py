"""計算の結果から作る、決算の仕訳。

計算した仕訳と、登録済みの仕訳を比べ、違うものだけを反対仕訳と新しい仕訳で置き換える。
"""

import hashlib
import json
from collections.abc import Sequence
from datetime import date

from service_platform.problems import conflict
from sqlalchemy import select

from books.store import schema
from books.types.adjustments import AdjustmentPlan as AdjustmentPlan
from books.types.adjustments import ApplyInput as ApplyInput
from books.types.adjustments import CalculationProblem as CalculationProblem
from books.types.adjustments import PlannedEntry as PlannedEntry
from books.types.adjustments import PlannedLine as PlannedLine
from books.types.adjustments import Status as Status
from books.types.journal import (
    AdjustmentType,
    EntryContent,
    JournalEntry,
    LineInput,
)
from books.usecase import journal
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed

type _Content = tuple[date, str, tuple[tuple[object, ...], ...]]


def plan(
    ctx: Context,
    year: int,
    kind: AdjustmentType,
    entries: Sequence[PlannedEntry],
    problems: Sequence[CalculationProblem] = (),
    basis: object = None,
) -> AdjustmentPlan:
    """basis は、仕訳に現れない計算の結果。変わったら、確かめ直しを求める。"""
    registered = active(ctx, year, kind)
    _, stale, missing = _compare(entries, registered)
    status: Status
    if not entries and not registered:
        status = "NONE"
    elif not registered:
        status = "MISSING"
    else:
        status = "STALE" if stale or missing else "CURRENT"
    content = json.dumps(
        [[e.model_dump(mode="json") for e in entries], basis], ensure_ascii=False, sort_keys=True
    )
    return AdjustmentPlan(
        year=year,
        status=status,
        input_hash=hashlib.sha256(content.encode()).hexdigest(),
        entries=list(entries),
        registered=registered,
        problems=list(problems),
    )


def apply(ctx: Context, planned: AdjustmentPlan, kind: AdjustmentType) -> dict[str, str]:
    """計算と違う仕訳だけを置き換え、key ごとの仕訳の ID を返す。"""
    if get_year(ctx, planned.year).state == "CLOSED":
        raise year_closed(planned.year)
    if planned.problems:
        raise conflict(
            "calculation_not_possible",
            "計算できないものがあります",
            reasons=[p.message for p in planned.problems],
        )
    kept, stale, missing = _compare(planned.entries, planned.registered)
    for entry in stale:
        journal.reverse(ctx, entry.id, "計算の結果に合わせた作り直し")
    ids = {key: entry.id for key, entry in kept.items()}
    for new in missing:
        ids[new.key] = journal.post(
            ctx,
            EntryContent(
                entry_date=new.entry_date,
                description=new.description,
                lines=[LineInput(**x.model_dump()) for x in new.lines],
            ),
            kind="ADJUSTMENT",
            adjustment_type=kind,
        )
    return ids


def check_hash(planned: AdjustmentPlan, data: ApplyInput) -> None:
    if planned.input_hash != data.expected_input_hash:
        raise conflict(
            "calculation_changed", "計算の内容が変わっています。もう一度確かめてください"
        )


def active(ctx: Context, year: int, kind: AdjustmentType) -> list[JournalEntry]:
    """有効な、その年分のその種類の仕訳。"""
    e = schema.journal_entry
    r = e.alias()
    ids = ctx.connection.execute(
        select(e.c.id)
        .outerjoin(r, r.c.reverses_entry_id == e.c.id)
        .where(
            e.c.target_year == year,
            e.c.adjustment_type == kind,
            e.c.state == "POSTED",
            r.c.id.is_(None),
        )
        .order_by(e.c.entry_date, e.c.entry_no)
    ).scalars()
    return journal.load_entries(ctx, list(ids))


def _compare(
    entries: Sequence[PlannedEntry], registered: Sequence[JournalEntry]
) -> tuple[dict[str, JournalEntry], list[JournalEntry], list[PlannedEntry]]:
    """そのまま使える仕訳、打ち消す仕訳、新しく作る仕訳。"""
    rest = list(registered)
    kept: dict[str, JournalEntry] = {}
    missing = []
    for planned in entries:
        same = next((x for x in rest if _content(x) == _planned(planned)), None)
        if same is None:
            missing.append(planned)
        else:
            rest.remove(same)
            kept[planned.key] = same
    return kept, rest, missing


def _planned(entry: PlannedEntry) -> _Content:
    return (
        entry.entry_date,
        entry.description,
        tuple(
            (
                x.side,
                x.account_code,
                x.amount,
                x.partner_id,
                x.tax_category_code,
                x.tax_date if x.tax_category_code else None,
                x.invoice_status,
            )
            for x in entry.lines
        ),
    )


def _content(entry: JournalEntry) -> _Content:
    return (
        entry.entry_date,
        entry.description,
        tuple(
            (
                x.side,
                x.account_code,
                x.amount,
                x.partner_id,
                x.tax_category_code,
                x.tax_date,
                x.invoice_status,
            )
            for x in journal.gross_lines(entry)
        ),
    )
