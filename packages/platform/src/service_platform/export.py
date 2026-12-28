"""1 つのサービスの分の、ZIP の材料の出力。

データベースの写し、毎月のデータベース、証憑を、tar の形で少しずつ渡す。最後のファイルが、
全体の一覧（part.json）か、失敗の理由（failure.json）になる。
"""

import hashlib
import logging
import sqlite3
import tarfile
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Annotated, Any, Protocol

from export_contract import FAILURE, PART, Check, Excluded, Failure, File, Part, Reason, Service
from export_contract import Request as ExportRequest
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Connection

from service_platform.backup import (
    BackupDirectory,
    BackupError,
    MonthlyDatabase,
    Repairer,
    inspect,
    reason_of,
    vacuum_into,
)
from service_platform.clock import now_utc
from service_platform.database import Database
from service_platform.ids import new_id
from service_platform.objectstore import ObjectDamaged, ObjectStore
from service_platform.problems import Problem

logger = logging.getLogger(__name__)

PREFIX = "/internal"
COPIES = ".export-*"
CHUNK = 1 << 20


@dataclass(frozen=True)
class ListedTable:
    """出力するときに作る CSV。"""

    path: str
    label: str
    content: bytes


@dataclass(frozen=True)
class Listing:
    """サービスごとに決める、証憑のパスと、利用者への説明。"""

    documents: list[File]
    notes: list[str]
    tables: list[ListedTable] = field(default_factory=list)


class Exportable(Protocol):
    database: Database
    store: ObjectStore
    backups: BackupDirectory

    def finish_repair(self, object_keys: Collection[str]) -> None: ...


@dataclass(frozen=True)
class Prepared:
    service: Service
    created_at: str
    # データベースの写し。ディレクトリからは消してあり、閉じると無くなる
    copy: IO[bytes]
    database: File
    monthly: dict[str, Path]
    tables: dict[str, bytes]
    files: list[File]
    notes: list[str]


def remove_copies(database: Path) -> None:
    """写している途中で強制終了したときの残りを消す。起動のときに呼ぶ。"""
    for path in database.parent.glob(COPIES):
        path.unlink(missing_ok=True)


def check(found: Exportable, service: Service, listing: Callable[[Connection], Listing]) -> Check:
    """写す前に、無いことが分かるファイルを見つける。バックアップにあれば、先に直す。"""
    with found.database.read() as connection:
        documents = listing(connection).documents
    keys = found.store.keys() if documents else set()
    monthly = found.backups.monthly()
    snapshots = _snapshots(service, monthly)
    missing = [f for f, m in zip(snapshots, monthly, strict=True) if not m.path.is_file()]
    repairer = Repairer(found.backups, found.store)
    missing += [
        f
        for f in documents
        if f.object_key and f.object_key not in keys and not repairer.repair(f.object_key, f.sha256)
    ]
    found.finish_repair(repairer.repaired)
    files = [*snapshots, *documents]
    return Check(
        service=service,
        # 出力した時点のデータベースも数える
        file_count=len(files) + 1,
        byte_size=sum(f.byte_size for f in files) + found.database.path.stat().st_size,
        problems=tuple(Excluded(file=f, reason="MISSING") for f in missing if not f.lost_at),
    )


def prepare(
    found: Exportable, service: Service, listing: Callable[[Connection], Listing]
) -> Prepared:
    """データベースを写し、写しから一覧を作る。一覧と中身を、同じ時点のものにするため。"""
    created_at = now_utc()
    path = found.database.path.with_name(COPIES.replace("*", new_id()))
    try:
        vacuum_into(found.database.path, path)
        revision, _ = inspect(path)
        copied = Database(path)
        try:
            with copied.read() as connection:
                listed = listing(connection)
        finally:
            copied.dispose()
        copy = path.open("rb")
        database = File(
            key="database",
            role="DATABASE",
            path=f"db-snapshot/latest/{service}.sqlite",
            sha256=hashlib.file_digest(copy, "sha256").hexdigest(),
            byte_size=path.stat().st_size,
            created_at=created_at,
            label="データベース",
            schema_revision=revision,
        )
    except BackupError as error:
        raise Problem(409, "export_failed", str(error)) from error
    except (OSError, sqlite3.Error) as error:
        raise Problem(500, "export_failed", _copy_failure(error)) from error
    finally:
        # 開いたまま消すので、この後にどう終わっても残らない
        path.unlink(missing_ok=True)
    monthly = found.backups.monthly()
    return Prepared(
        service=service,
        created_at=created_at,
        copy=copy,
        database=database,
        monthly={m.name: m.path for m in monthly},
        tables={t.path: t.content for t in listed.tables},
        files=[
            *_snapshots(service, monthly),
            *(_table(t, created_at) for t in listed.tables),
            *listed.documents,
        ],
        notes=listed.notes,
    )


def _snapshots(service: Service, monthly: Iterable[MonthlyDatabase]) -> list[File]:
    return [
        File(
            key=m.name,
            role="MONTHLY",
            path=f"db-snapshot/{m.month}/{service}.sqlite",
            sha256=m.sha256,
            byte_size=m.byte_size,
            created_at=m.created_at,
            label="毎月のデータベース",
            schema_revision=m.schema_revision,
        )
        for m in monthly
    ]


def _table(table: ListedTable, created_at: str) -> File:
    return File(
        key=table.path,
        role="TABLE",
        path=table.path,
        sha256=hashlib.sha256(table.content).hexdigest(),
        byte_size=len(table.content),
        created_at=created_at,
        label=table.label,
    )


def _copy_failure(error: OSError | sqlite3.Error) -> str:
    code = getattr(error, "sqlite_errorcode", None)
    if isinstance(error, OSError) or code == sqlite3.SQLITE_FULL:
        return "データベースを写せません。空き容量を確かめてください"
    if code == sqlite3.SQLITE_BUSY:
        return "データベースを写せません。少し待って、もう一度試してください"
    if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        return "データベースが壊れています"
    return "データベースを写せません"


def stream(prepared: Prepared, found: Exportable, allowed: Collection[str]) -> Iterator[bytes]:
    """tar の内容。壊れた証憑は、バックアップの正しいファイルで直してから入れる。

    直せないもののうち、allowed にあるものと、元のファイルも無いと確かめたものは除く。
    ほかにもあれば、残りも確かめて、まとめて知らせて終わる。
    """
    repairer = Repairer(found.backups, found.store)
    try:
        yield from _stream(prepared, found.store, repairer, allowed)
    finally:
        # 途中で切れても、直したことは残す
        found.finish_repair(repairer.repaired)


def _stream(
    prepared: Prepared, store: ObjectStore, repairer: Repairer, allowed: Collection[str]
) -> Iterator[bytes]:
    sent: list[File] = [prepared.database]
    excluded: list[Excluded] = []
    problems: list[Excluded] = []
    with prepared.copy as copy:
        copy.seek(0)
        yield from _member(prepared.database, iter(lambda: copy.read(CHUNK), b""))
    try:
        for file in prepared.files:
            content = _read(file, prepared, store, repairer)
            if not isinstance(content, bytes):
                found = Excluded(file=file, reason=content)
                (excluded if file.lost_at or file.key in allowed else problems).append(found)
            elif not problems:
                yield from _member(file, [content])
                sent.append(file)
    except Problem as error:
        yield from _last(FAILURE, Failure(title=error.title))
        return
    if problems:
        title = "壊れているか、保管場所に無いファイルがあります"
        yield from _last(FAILURE, Failure(title=title, problems=tuple(problems)))
        return
    part = Part(
        service=prepared.service,
        created_at=prepared.created_at,
        files=tuple(sent),
        excluded=tuple(excluded),
        notes=tuple(prepared.notes),
    )
    yield from _last(PART, part)


def _read(file: File, prepared: Prepared, store: ObjectStore, repairer: Repairer) -> bytes | Reason:
    """渡す前に、記録したハッシュと合うことを確かめる。どれも、メモリに収まる大きさ。"""
    if file.role == "TABLE":
        return prepared.tables[file.key]
    try:
        if file.role == "MONTHLY":
            content = prepared.monthly[file.key].read_bytes()
            is_same = hashlib.sha256(content).hexdigest() == file.sha256
            return content if is_same else "DAMAGED"
    except FileNotFoundError:
        return "MISSING"
    except OSError:
        return "DAMAGED"
    assert file.object_key is not None
    try:
        return store.load(file.object_key, file.sha256)
    except (FileNotFoundError, ObjectDamaged) as error:
        if repairer.repair(file.object_key, file.sha256):
            return store.load(file.object_key, file.sha256)
        return reason_of(error)


def _member(file: File, content: Iterable[bytes]) -> Iterator[bytes]:
    yield _header(file.path, file.byte_size, file.created_at)
    yield from content
    yield b"\0" * (-file.byte_size % tarfile.BLOCKSIZE)


def _header(name: str, size: int, created_at: str) -> bytes:
    info = tarfile.TarInfo(name)
    info.size = size
    info.mtime = int(datetime.fromisoformat(created_at).timestamp())
    return info.tobuf(tarfile.PAX_FORMAT, "utf-8")


def _last(name: str, body: BaseModel) -> Iterator[bytes]:
    content = body.model_dump_json().encode()
    yield _header(name, len(content), now_utc())
    yield content
    yield b"\0" * (-len(content) % tarfile.BLOCKSIZE)
    yield b"\0" * tarfile.BLOCKSIZE * 2


def create_router(
    services: Callable[..., Any], service: Service, listing: Callable[[Connection], Listing]
) -> APIRouter:
    """データベースの全体を渡すので、gateway から届かないパスに置く。"""
    router = APIRouter(prefix=PREFIX, include_in_schema=False)
    Found = Annotated[Exportable, Depends(services)]  # noqa: N806

    @router.get("/export")
    def check_export(found: Found) -> Check:
        return check(found, service, listing)

    @router.post("/export")
    def export(body: ExportRequest, found: Found) -> StreamingResponse:
        prepared = prepare(found, service, listing)
        return StreamingResponse(
            stream(prepared, found, set(body.allowed)), media_type="application/x-tar"
        )

    return router
