"""ダウンロードした ZIP の、自分のサービスの分の検査と、バックアップへの展開。

書式は docs/design/system/export.md に書く。
"""

import hashlib
import json
import lzma
import re
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import IO, BinaryIO

from export_contract import MANIFEST, READABLE_FORMATS, Excluded, File, Manifest, Part
from pydantic import ValidationError

from service_platform.backup import NEWER, BackupDirectory, BackupError, Content, ExcludedObject
from service_platform.clock import JST

OBJECT_KEY = re.compile(r"documents/([0-9a-f]{2})/(\1[0-9a-f]{62})")
BROKEN = (
    "ZIP が壊れているか、途中で切れています。もう一度ダウンロードするか、別の控えを使ってください"
)
UNREADABLE = "ZIP を読めません。ZIP を置いたディスクを確かめてください"
BROKEN_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    zlib.error,
    lzma.LZMAError,
    EOFError,
    KeyError,
    ValueError,
    OverflowError,
    # 知らない圧縮の方式と、暗号化された ZIP
    RuntimeError,
)
# 一覧は全部をメモリに読むので、大きさを限る。証憑 5,000 件で約 3 MB
MAX_LIST_BYTES = 100 * 1024 * 1024
SUFFIX = "from-zip"
CHUNK = 1 << 20


class NotIncluded(Exception):
    """この ZIP に、自分のサービスの分が無い。"""


@contextmanager
def _opened(path: Path) -> Iterator[zipfile.ZipFile]:
    """ZIP を読む間の誤りを、利用者に見せる理由にする。"""
    try:
        with zipfile.ZipFile(path) as archive:
            yield archive
    except FileNotFoundError as error:
        raise BackupError("ZIP がありません") from error
    except PermissionError as error:
        raise BackupError("ZIP を読む権限がありません") from error
    except OSError as error:
        raise BackupError(UNREADABLE) from error
    # 壊れ方によって、zipfile は zlib や文字コードの誤りも、そのまま出す
    except BROKEN_ERRORS as error:
        raise BackupError(BROKEN) from error


def _manifest(archive: zipfile.ZipFile) -> Manifest:
    if archive.getinfo(MANIFEST).file_size > MAX_LIST_BYTES:
        raise BackupError(BROKEN)
    try:
        content = json.loads(archive.read(MANIFEST))
        if isinstance(content, dict) and content.get("format") not in READABLE_FORMATS:
            raise BackupError(NEWER)
        return Manifest.model_validate(content)
    except (ValueError, ValidationError) as error:
        raise BackupError(BROKEN) from error


def _part(manifest: Manifest, service: str, known_revisions: Iterable[str]) -> Part:
    part = next((p for p in manifest.parts if p.service == service), None)
    if part is None:
        raise NotIncluded
    revisions = {f.schema_revision for f in part.files if f.role in ("DATABASE", "MONTHLY")}
    if not revisions <= set(known_revisions):
        raise BackupError(NEWER)
    if len([f for f in part.files if f.role == "DATABASE"]) != 1:
        raise BackupError(BROKEN)
    return part


def verify(path: Path, service: str, known_revisions: Iterable[str]) -> Part:
    """何も書かずに、自分の分の全部のファイルを確かめる。"""
    with _opened(path) as archive:
        manifest = _manifest(archive)
        part = _part(manifest, service, known_revisions)
        for name, sha256 in manifest.texts.items():
            _copy(archive, name, sha256, archive.getinfo(name).file_size, None)
        for file in part.files:
            _copy(archive, file.path, file.sha256, file.byte_size, None)
    return part


def load(path: Path, backups: BackupDirectory, known_revisions: Iterable[str]) -> tuple[str, Part]:
    """自分の分を、今のバックアップと同じ書式に展開し、その名前を返す。今のデータは変えない。

    毎月のデータベースも、元の名前のバックアップにする。証憑は含めない。
    """
    with _opened(path) as archive:
        manifest = _manifest(archive)
        part = _part(manifest, backups.service, known_revisions)
        database = next(f for f in part.files if f.role == "DATABASE")
        # 同じ内容の証憑は、1 回だけ書く
        objects = {_object_key(f): f for f in part.files if f.role == "DOCUMENT"}
        created_at = datetime.fromisoformat(manifest.created_at).astimezone(JST)
        name = f"{created_at:%Y%m%d-%H%M%S}-{SUFFIX}"
        backups.load(name, _content(archive, database, objects, _excluded(part)), part.created_at)
        for file in part.files:
            if file.role == "MONTHLY" and not backups.has(file.key):
                backups.load(file.key, _content(archive, file, None), file.created_at)
    return name, part


def _excluded(part: Part) -> tuple[ExcludedObject, ...]:
    """ZIP から除いた証憑を、バックアップの記録に引き継ぐ。"""
    found: dict[str, ExcludedObject] = {}
    for item in part.excluded:
        if item.file.role == "DOCUMENT":
            key = _object_key(item.file)
            ids = found[key].document_ids if key in found else ()
            found[key] = ExcludedObject(key, item.reason, (*ids, item.file.key))
    return tuple(found.values())


def _object_key(file: File) -> str:
    """書き込み先になるので、決まった形で、内容のハッシュと合うものだけを使う。"""
    found = OBJECT_KEY.fullmatch(file.object_key or "")
    if not found or found[2] != file.sha256:
        raise BackupError(BROKEN)
    return found[0]


def _content(
    archive: zipfile.ZipFile,
    database: File,
    objects: dict[str, File] | None,
    excluded: tuple[ExcludedObject, ...] = (),
) -> Content:
    def writer(file: File) -> Callable[[BinaryIO], None]:
        return lambda target: _copy(archive, file.path, file.sha256, file.byte_size, target)

    return Content(
        schema_revision=database.schema_revision or "",
        database=(database.sha256, database.byte_size, writer(database)),
        objects=None
        if objects is None
        else {key: (f.sha256, f.byte_size, writer(f)) for key, f in objects.items()},
        excluded=excluded,
    )


def _copy(
    archive: zipfile.ZipFile, name: str, sha256: str, byte_size: int, target: BinaryIO | None
) -> None:
    # 記録より大きい内容で、置き場をいっぱいにさせない。zipfile は、この大きさまでしか読まない
    if archive.getinfo(name).file_size != byte_size:
        raise BackupError(BROKEN)
    digest = hashlib.sha256()
    with archive.open(name) as source:
        while chunk := _read(source):
            digest.update(chunk)
            if target:
                target.write(chunk)
    if digest.hexdigest() != sha256:
        raise BackupError(BROKEN)


def _read(source: IO[bytes]) -> bytes:
    """読む側の失敗を、書く側の空き容量の不足と取り違えない。"""
    try:
        return source.read(CHUNK)
    except OSError as error:
        raise BackupError(UNREADABLE) from error


def describe(excluded: Iterable[Excluded]) -> Iterator[str]:
    """復元しても戻らないファイルを、利用者が見分けられる形にする。"""
    reasons = {"MISSING": "保管場所に無かった", "DAMAGED": "壊れていた"}
    for item in excluded:
        file = item.file
        amount = None if file.amount is None else f"{file.amount:,} 円"
        known = (file.label, file.transaction_date, file.counterparty, amount, file.file_name)
        yield f"{'、'.join(x for x in known if x)}（出力したときに、{reasons[item.reason]}）"
