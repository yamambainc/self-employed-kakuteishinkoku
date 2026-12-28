"""ダウンロードした ZIP の、自分のサービスの分の検査と、バックアップへの展開。

書式は docs/design/system/export.md に書く。
"""

import hashlib
import json
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from export_contract import FORMAT, MANIFEST, Excluded, File, Manifest, Part
from pydantic import ValidationError

from service_platform.backup import NEWER, BackupDirectory, BackupError, Content
from service_platform.clock import JST

OBJECT_KEY = re.compile(r"documents/([0-9a-f]{2})/(\1[0-9a-f]{62})")
BROKEN = (
    "ZIP が壊れているか、途中で切れています。もう一度ダウンロードするか、別の控えを使ってください"
)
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
    # 展開の途中の誤りは、zlib.error や EOFError になることもある
    except (zipfile.BadZipFile, zipfile.LargeZipFile, KeyError, EOFError) as error:
        raise BackupError(BROKEN) from error


def _manifest(archive: zipfile.ZipFile) -> Manifest:
    try:
        content = json.loads(archive.read(MANIFEST))
        if isinstance(content, dict) and content.get("format") != FORMAT:
            raise BackupError(NEWER)
        return Manifest.model_validate(content)
    except (ValueError, ValidationError) as error:
        raise BackupError(BROKEN) from error


def _part(manifest: Manifest, service: str, known_revisions: Iterable[str]) -> Part:
    part = next((p for p in manifest.parts if p.service == service), None)
    if part is None:
        raise NotIncluded
    revisions = {f.schema_revision for f in part.files if f.role != "DOCUMENT"}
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
            _copy(archive, name, sha256, None)
        for file in part.files:
            _copy(archive, file.path, file.sha256, None)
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
        backups.load(name, _content(archive, database, objects), part.created_at)
        for file in part.files:
            if file.role == "MONTHLY" and not backups.has(file.key):
                backups.load(file.key, _content(archive, file, None), file.created_at)
    return name, part


def _object_key(file: File) -> str:
    """書き込み先になるので、決まった形で、内容のハッシュと合うものだけを使う。"""
    found = OBJECT_KEY.fullmatch(file.object_key or "")
    if not found or found[2] != file.sha256:
        raise BackupError(BROKEN)
    return found[0]


def _content(archive: zipfile.ZipFile, database: File, objects: dict[str, File] | None) -> Content:
    def writer(file: File) -> Callable[[BinaryIO], None]:
        return lambda target: _copy(archive, file.path, file.sha256, target)

    return Content(
        schema_revision=database.schema_revision or "",
        database=(database.sha256, database.byte_size, writer(database)),
        objects=None
        if objects is None
        else {key: (f.sha256, f.byte_size, writer(f)) for key, f in objects.items()},
    )


def _copy(archive: zipfile.ZipFile, name: str, sha256: str, target: BinaryIO | None) -> None:
    digest = hashlib.sha256()
    try:
        with archive.open(name) as source:
            while chunk := source.read(CHUNK):
                digest.update(chunk)
                if target:
                    target.write(chunk)
    except OSError:
        raise
    except Exception as error:
        raise BackupError(BROKEN) from error
    if digest.hexdigest() != sha256:
        raise BackupError(BROKEN)


def describe(excluded: Iterable[Excluded]) -> Iterator[str]:
    """復元しても戻らないファイルを、利用者が見分けられる形にする。"""
    reasons = {"MISSING": "保管場所に無かった", "DAMAGED": "壊れていた"}
    for item in excluded:
        file = item.file
        amount = None if file.amount is None else f"{file.amount:,} 円"
        known = (file.label, file.transaction_date, file.counterparty, amount, file.file_name)
        yield f"{'、'.join(x for x in known if x)}（出力したときに、{reasons[item.reason]}）"
