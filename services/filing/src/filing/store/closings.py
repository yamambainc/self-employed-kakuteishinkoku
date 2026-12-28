"""取り込んだ決算。"""

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Row, select

from filing.store import schema
from filing.types.closings import Kind


@dataclass(frozen=True)
class StoredClosing:
    id: str
    year: int
    kind: Kind
    snapshot_id: str | None
    revision: int | None
    snapshot_created_at: str | None
    # 契約の形の JSON
    content: bytes
    content_sha256: str
    trial_notes: list[str]
    imported_at: str


def active(connection: Connection, year: int) -> StoredClosing | None:
    """計算に使う決算。取り込んでいなければ None。"""
    i, y = schema.closing_import, schema.filing_year
    row = connection.execute(
        select(i).join(y, y.c.active_import_id == i.c.id).where(y.c.year == year)
    ).one_or_none()
    return _closing(row) if row else None


def _closing(row: Row[Any]) -> StoredClosing:
    return StoredClosing(
        id=row.id,
        year=row.year,
        kind=row.kind,
        snapshot_id=row.snapshot_id,
        revision=row.revision,
        snapshot_created_at=row.snapshot_created_at,
        content=row.content,
        content_sha256=row.content_sha256,
        trial_notes=json.loads(row.trial_notes_json) if row.trial_notes_json else [],
        imported_at=row.imported_at,
    )


def insert(
    connection: Connection,
    import_id: str,
    year: int,
    *,
    kind: Kind,
    snapshot_id: str | None,
    revision: int | None,
    snapshot_created_at: str | None,
    contract_version: str,
    content: bytes,
    content_sha256: str,
    trial_notes: list[str] | None,
    imported_at: str,
    actor: str,
) -> None:
    """trial_notes は、試算のときだけ渡す。"""
    notes = None if trial_notes is None else json.dumps(trial_notes, ensure_ascii=False)
    connection.execute(
        schema.closing_import.insert().values(
            id=import_id,
            year=year,
            kind=kind,
            snapshot_id=snapshot_id,
            revision=revision,
            snapshot_created_at=snapshot_created_at,
            contract_version=contract_version,
            content=content,
            content_sha256=content_sha256,
            trial_notes_json=notes,
            imported_at=imported_at,
            actor=actor,
        )
    )
