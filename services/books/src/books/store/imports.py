"""取込の履歴と、明細のもとになったファイルの行。"""

import json
from collections.abc import Sequence
from typing import Any

from service_platform import paging
from sqlalchemy import Connection, Row, func, select

from books.domain.statement import Statement
from books.store import schema
from books.types.imports import ImportPage, ImportRecord
from books.types.sources import Period


def history(connection: Connection, cursor: str | None, limit: int) -> ImportPage:
    """取込の履歴を、新しい順に返す。"""
    f, s, d = schema.import_file, schema.import_source, schema.document
    total = connection.execute(select(func.count()).select_from(f)).scalar_one()
    query = (
        select(f, s.c.name.label("source_name"), d.c.file_name)
        .join(s, s.c.id == f.c.source_id)
        .join(d, d.c.id == f.c.document_id)
        .order_by(f.c.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        # 新しい順なので、cursor より小さい ID を続きとする
        query = query.where(f.c.id < paging.decode(cursor, 1)[0])
    rows = connection.execute(query).all()
    page = rows[:limit]
    return ImportPage(
        items=[_record(r) for r in page],
        total=total,
        next_cursor=paging.encode([page[-1].id]) if len(rows) > limit else None,
    )


def _record(row: Row[Any]) -> ImportRecord:
    return ImportRecord(
        id=row.id,
        imported_at=row.imported_at,
        source_id=row.source_id,
        source_name=row.source_name,
        format=row.format,
        file_name=row.file_name,
        document_id=row.document_id,
        period=Period(start=row.period_from, end=row.period_to),
        new_count=row.new_count,
        duplicate_count=row.duplicate_count,
    )


def insert(
    connection: Connection,
    import_id: str,
    statement: Statement,
    *,
    format_code: str,
    source_id: str,
    document_id: str,
    new_count: int,
    duplicate_count: int,
    imported_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.import_file.insert().values(
            id=import_id,
            source_id=source_id,
            document_id=document_id,
            format=format_code,
            period_from=statement.period_from.isoformat(),
            period_to=statement.period_to.isoformat(),
            exported_on=statement.exported_on.isoformat(),
            opening_amount=statement.opening_amount,
            closing_amount=statement.closing_amount,
            new_count=new_count,
            duplicate_count=duplicate_count,
            imported_at=imported_at,
            actor=actor,
        )
    )


def insert_origins(
    connection: Connection, import_id: str, origins: Sequence[tuple[int, str, Sequence[str]]]
) -> None:
    """明細が、ファイルのどの行から来たか。origins は、行の番号、明細の ID、行の内容の組。"""
    if not origins:
        return
    connection.execute(
        schema.source_line_origin.insert(),
        [
            {
                "import_file_id": import_id,
                "row_no": row_no,
                "source_line_id": line_id,
                "raw_json": json.dumps(list(raw), ensure_ascii=False),
            }
            for row_no, line_id, raw in origins
        ],
    )
