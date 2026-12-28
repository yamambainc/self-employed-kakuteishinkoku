"""証憑のファイルの登録と、取り出し。"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from fastapi.responses import StreamingResponse
from sqlalchemy import Connection, Table

from service_platform import losses
from service_platform.clock import now_utc
from service_platform.files import INLINE_TYPES, Received
from service_platform.ids import new_id
from service_platform.objectstore import ObjectStore
from service_platform.problems import Problem


@dataclass(frozen=True)
class StoredFile:
    """保管したファイルの場所と、利用者に見せる名前。"""

    object_key: str
    file_name: str
    media_type: str
    byte_size: int


def insert(
    connection: Connection, table: Table, received: Received, actor: str, **values: Any
) -> str:
    """保管したファイルを指す行を作る。"""
    document_id = new_id()
    connection.execute(
        table.insert().values(
            id=document_id,
            object_key=received.object_key,
            sha256=received.sha256,
            file_name=received.file_name,
            media_type=received.media_type,
            byte_size=received.byte_size,
            created_at=now_utc(),
            actor=actor,
            **values,
        )
    )
    # 同じファイルを保管し直したので、無いと確かめたものも、また開ける
    losses.close(connection, table.metadata, received.object_key)
    return document_id


def stream(store: ObjectStore, file: StoredFile) -> StreamingResponse:
    try:
        body = store.read(file.object_key)
    except FileNotFoundError as error:
        raise Problem(404, "file_missing", "証憑のファイルが、保管場所にありません") from error
    placement = "inline" if file.media_type in INLINE_TYPES else "attachment"
    return StreamingResponse(
        body,
        media_type=file.media_type,
        headers={
            "Content-Disposition": f"{placement}; filename*=UTF-8''{quote(file.file_name, safe='')}",
            "Content-Length": str(file.byte_size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
