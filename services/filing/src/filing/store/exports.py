"""ZIP に入れる証憑の、パスと一覧に使う値。"""

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import Connection, select

from filing.store import schema


@dataclass(frozen=True)
class ExportedDocument:
    id: str
    kind: str
    object_key: str
    sha256: str
    byte_size: int
    file_name: str
    media_type: str
    created_at: str
    is_paper_copy: bool
    void_reason: str | None
    lost_at: str | None
    # 保存した書類だけ
    report_year: int | None


@dataclass(frozen=True)
class LinkedTarget:
    """結び付く申告情報か、繰越損失。"""

    year: int
    is_loss: bool


def documents(connection: Connection) -> list[ExportedDocument]:
    """無効にしたものと、古くなった書類も含む、すべての証憑。登録した順。"""
    d, g = schema.document, schema.generated_report
    x = schema.platform.document_file_loss
    rows = connection.execute(
        select(d, g.c.year.label("report_year"), x.c.confirmed_at.label("lost_at"))
        .outerjoin(g, g.c.document_id == d.c.id)
        .outerjoin(x, (x.c.document_id == d.c.id) & x.c.found_at.is_(None))
        .order_by(d.c.id)
    )
    return [
        ExportedDocument(
            id=r.id,
            kind=r.kind,
            object_key=r.object_key,
            sha256=r.sha256,
            byte_size=r.byte_size,
            file_name=r.file_name,
            media_type=r.media_type,
            created_at=r.created_at,
            is_paper_copy=r.received_as == "PAPER_COPY",
            void_reason=r.void_reason,
            lost_at=r.lost_at,
            report_year=r.report_year,
        )
        for r in rows
    ]


def linked_targets(connection: Connection) -> dict[str, list[LinkedTarget]]:
    """証憑の ID ごとの、結び付く相手。消した申告情報を除く。"""
    k, i, c = schema.document_link, schema.filing_input, schema.loss_carryover
    found: dict[str, list[LinkedTarget]] = defaultdict(list)
    for r in connection.execute(
        select(k.c.document_id, i.c.year, c.c.origin_year)
        .outerjoin(i, i.c.id == k.c.filing_input_id)
        .outerjoin(c, c.c.id == k.c.loss_carryover_id)
        .where(k.c.unlinked_at.is_(None))
        .order_by(k.c.id)
    ):
        year = r.year if r.year is not None else r.origin_year
        if year is not None:
            found[r.document_id].append(LinkedTarget(year, r.origin_year is not None))
    return found
