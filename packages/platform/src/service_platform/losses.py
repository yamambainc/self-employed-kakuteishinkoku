"""証憑のファイルが、手元にも無いことを確かめた記録。"""

import logging
from collections.abc import Iterable

from sqlalchemy import Connection, MetaData, Table, select

from service_platform.clock import now_utc
from service_platform.database import Database
from service_platform.ids import new_id

logger = logging.getLogger(__name__)


def _tables(metadata: MetaData) -> tuple[Table, Table]:
    return metadata.tables["document"], metadata.tables["document_file_loss"]


def record(connection: Connection, metadata: MetaData, object_key: str, actor: str) -> None:
    """同じファイルを指す、すべての証憑に付ける。すでに付いていれば、そのままにする。"""
    d, x = _tables(metadata)
    known = select(x.c.document_id).where(x.c.found_at.is_(None))
    wanted = select(d.c.id).where(d.c.object_key == object_key, d.c.id.not_in(known))
    for document_id in connection.execute(wanted).scalars().all():
        connection.execute(
            x.insert().values(
                id=new_id(), document_id=document_id, confirmed_at=now_utc(), actor=actor
            )
        )


def close(connection: Connection, metadata: MetaData, object_key: str) -> None:
    """正しいファイルを戻したので、記録を終わりにする。"""
    d, x = _tables(metadata)
    documents = select(d.c.id).where(d.c.object_key == object_key)
    connection.execute(
        x.update()
        .where(x.c.document_id.in_(documents), x.c.found_at.is_(None))
        .values(found_at=now_utc())
    )


def finish_repair(database: Database, metadata: MetaData, object_keys: Iterable[str]) -> None:
    """直した証憑を ID でログに残し、無いと確かめた記録があれば終える。"""
    d, _ = _tables(metadata)
    with database.write() as connection:
        for key in object_keys:
            ids = connection.execute(select(d.c.id).where(d.c.object_key == key)).scalars().all()
            logger.warning("repaired document files: %s", ", ".join(ids))
            close(connection, metadata, key)
