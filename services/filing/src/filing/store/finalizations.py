"""申告の確定と解除の記録と、確定したときの計算。"""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Connection, select

from filing.store import schema


@dataclass(frozen=True)
class FilingEvent:
    id: str
    kind: Literal["FINALIZE", "UNFINALIZE"]
    closing_import_id: str
    calculation_run_id: str
    occurred_at: str


def latest_event(connection: Connection, year: int) -> FilingEvent | None:
    """その年分の、最後の確定か解除の記録。"""
    e = schema.filing_year_event
    row = connection.execute(
        select(e).where(e.c.year == year).order_by(e.c.occurred_at.desc(), e.c.id.desc()).limit(1)
    ).one_or_none()
    if row is None:
        return None
    return FilingEvent(
        id=row.id,
        kind=row.kind,
        closing_import_id=row.closing_import_id,
        calculation_run_id=row.calculation_run_id,
        occurred_at=row.occurred_at,
    )


def insert_event(
    connection: Connection,
    event_id: str,
    year: int,
    kind: Literal["FINALIZE", "UNFINALIZE"],
    *,
    reason: str | None,
    import_id: str,
    run_id: str,
    actor: str,
    occurred_at: str,
) -> None:
    connection.execute(
        schema.filing_year_event.insert().values(
            id=event_id,
            year=year,
            kind=kind,
            reason=reason,
            closing_import_id=import_id,
            calculation_run_id=run_id,
            actor=actor,
            occurred_at=occurred_at,
        )
    )


def run_hash(connection: Connection, run_id: str) -> str | None:
    """確定したときの、計算の入力と結果のハッシュ。"""
    r = schema.calculation_run
    return connection.execute(select(r.c.input_hash).where(r.c.id == run_id)).scalar()


def insert_run(
    connection: Connection,
    run_id: str,
    year: int,
    *,
    import_id: str,
    input_hash: str,
    input_json: str,
    result_json: str,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.calculation_run.insert().values(
            id=run_id,
            year=year,
            closing_import_id=import_id,
            input_hash=input_hash,
            input_json=input_json,
            result_json=result_json,
            created_at=created_at,
            actor=actor,
        )
    )
