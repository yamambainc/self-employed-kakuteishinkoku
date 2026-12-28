"""1 つのサービスの、データベースと証憑のバックアップと復元。

ディレクトリの形は docs/design/system/backup.md に書く。
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from service_platform.clock import JST, now_utc
from service_platform.objectstore import ObjectDamaged, ObjectStore

NAME = re.compile(r"[0-9]{8}-[0-9]{6}(?:-[a-z][a-z-]*)?")
DATABASE = "database.sqlite"
MANIFEST = "manifest.json"
MONTHLY = "monthly"
# 書式を変えたら番号を上げ、前の番号も読めるままにする
FORMAT = 1
READABLE_FORMATS = (1,)
UNWRITABLE = "バックアップの置き場に書き込めません。空き容量と権限を確かめてください"
NEWER = "新しい版のツールで作ったバックアップです。ツールを更新してください"


class BackupError(Exception):
    """利用者に見せてよい理由を持つ。"""


@dataclass(frozen=True)
class Backup:
    name: str
    created_at: str
    schema_revision: str
    # 証憑のファイルも入っているか。復元の直前の退避などでは、データベースだけになる
    has_objects: bool
    byte_size: int


@dataclass(frozen=True)
class MonthlyDatabase:
    """毎月の自動のバックアップの、データベース。"""

    name: str
    # YYYY-MM
    month: str
    path: Path
    sha256: str
    # ファイルが無ければ 0
    byte_size: int
    created_at: str
    schema_revision: str


# SHA-256、大きさ、内容を書く処理
Source = tuple[str, int, Callable[[BinaryIO], None]]


@dataclass(frozen=True)
class Content:
    """ほかの書式から作る、1 回分の内容。"""

    schema_revision: str
    database: Source
    # データベースだけなら None
    objects: dict[str, Source] | None


def new_name(suffix: str = "") -> str:
    name = datetime.now(JST).strftime("%Y%m%d-%H%M%S")
    return f"{name}-{suffix}" if suffix else name


def this_month() -> str:
    """今月の分の名前の先頭。日本時間の YYYYMM。"""
    return new_name()[:6]


class BackupDirectory:
    def __init__(self, root: Path, service: str) -> None:
        self._root = root
        self._service = service
        self._partial = f".{service}.partial"

    @property
    def service(self) -> str:
        return self._service

    def _path(self, name: str) -> Path:
        if not NAME.fullmatch(name):
            raise BackupError("バックアップの名前が正しくありません")
        return self._root / name / self._service

    def unused_name(self, suffix: str = "") -> str:
        """自動で取るバックアップの名前。このサービスが同じ秒に取ったものがあれば、次の秒を待つ。"""
        while self._path(name := new_name(suffix)).exists():
            time.sleep(0.1)
        return name

    def remove_partial(self) -> None:
        """写している途中で終了したときの残りを消す。ほかに写す処理が無い、起動のときに呼ぶ。"""
        for partial in self._root.glob(f"*/{self._partial}"):
            shutil.rmtree(partial, ignore_errors=True)
            _remove_if_empty(partial.parent)

    def monthly(self) -> list[MonthlyDatabase]:
        """月ごとに 1 つ。同じ月に複数あれば、最後のもの。古い順。"""
        found: dict[str, MonthlyDatabase] = {}
        for backup in reversed(self.list(f"*-{MONTHLY}")):
            directory = self._path(backup.name)
            path = directory / DATABASE
            month = f"{backup.name[:4]}-{backup.name[4:6]}"
            found[month] = MonthlyDatabase(
                name=backup.name,
                month=month,
                path=path,
                sha256=json.loads((directory / MANIFEST).read_text())["files"][DATABASE],
                byte_size=path.stat().st_size if path.is_file() else 0,
                created_at=backup.created_at,
                schema_revision=backup.schema_revision,
            )
        return list(found.values())

    def list(self, names: str = "*") -> list[Backup]:
        """新しい順。names は、名前を絞り込む glob のパターン。"""
        found = []
        for path in sorted(self._root.glob(f"{names}/{self._service}/{MANIFEST}"), reverse=True):
            name = path.parent.parent.name
            try:
                manifest = json.loads(path.read_text())
            except OSError, ValueError:
                # 壊れたものは、無いものとして扱う
                continue
            # 新しい版のツールで取ったものは、項目が違うことがあるので出さない
            if NAME.fullmatch(name) and manifest.get("format") in READABLE_FORMATS:
                found.append(_describe(name, manifest))
        return found

    def create(self, database: Path, store: ObjectStore | None, name: str) -> Backup:
        """store を省くと、データベースだけを写す。"""
        target = self._path(name)
        if target.exists():
            raise BackupError("同じ名前のバックアップがあります")
        partial = target.with_name(self._partial)
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        # 写し始める前の日時とする。写している間の変更が、入ったように見えないようにするため
        created_at = now_utc()
        try:
            copy = partial / DATABASE
            try:
                vacuum_into(database, copy)
            except sqlite3.OperationalError as error:
                # 容量の不足。元のデータベースのロック待ちなどは含めない
                if error.sqlite_errorcode == sqlite3.SQLITE_FULL:
                    raise BackupError(UNWRITABLE) from error
                raise
            revision, objects = inspect(copy)
            files = {DATABASE: _sha256(copy)}
            if store is not None:
                previous = self._previous_objects()
                for key, sha256 in objects.items():
                    _copy_object(store, key, sha256, partial / "objects" / key, previous)
                    files[f"objects/{key}"] = sha256
            manifest = {
                "format": FORMAT,
                "service": self._service,
                "created_at": created_at,
                "schema_revision": revision,
                "has_objects": store is not None,
                "byte_size": sum((partial / f).stat().st_size for f in files),
                "files": files,
            }
            _write_text(partial / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            _verify(partial, manifest)
            partial.rename(target)
            _sync_directory(target.parent)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            _remove_if_empty(target.parent)
            raise
        return _describe(name, manifest)

    def has(self, name: str) -> bool:
        return self._path(name).exists()

    def load(self, name: str, content: Content, created_at: str) -> None:
        """ほかの書式から、同じ名前と内容の 1 回分を作る。すでにあれば、検査だけをする。"""
        target = self._path(name)
        files = {DATABASE: content.database}
        files |= {f"objects/{key}": source for key, source in (content.objects or {}).items()}
        manifest = {
            "format": FORMAT,
            "service": self._service,
            "created_at": created_at,
            "schema_revision": content.schema_revision,
            "has_objects": content.objects is not None,
            "byte_size": sum(size for _, size, _ in files.values()),
            "files": {file: sha256 for file, (sha256, _, _) in files.items()},
        }
        if target.exists():
            try:
                found = self.verify(name, (content.schema_revision,))
            except BackupError:
                found = {}
            if found.get("files") != manifest["files"]:
                raise BackupError(
                    f"前に展開した backup/{name}/{self._service} が、壊れているか、この ZIP と違います。"
                    "このフォルダを消してから、もう一度実行してください"
                )
            return
        partial = target.with_name(self._partial)
        shutil.rmtree(partial, ignore_errors=True)
        try:
            partial.mkdir(parents=True)
            if shutil.disk_usage(partial).free < sum(size for _, size, _ in files.values()):
                raise BackupError(UNWRITABLE)
            for file, (_, _, write) in files.items():
                path = partial / file
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("wb") as out:
                    write(out)
                    out.flush()
                    os.fsync(out.fileno())
            _write_text(partial / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            partial.rename(target)
            _sync_directory(target.parent)
        except BaseException as error:
            shutil.rmtree(partial, ignore_errors=True)
            _remove_if_empty(target.parent)
            if isinstance(error, OSError):
                raise BackupError(UNWRITABLE) from error
            raise

    def _previous_objects(self) -> Path | None:
        for backup in self.list():
            if backup.has_objects:
                return self._path(backup.name) / "objects"
        return None

    def verify(self, name: str, known_revisions: Iterable[str]) -> dict[str, Any]:
        """何も変えずに、復元できるバックアップであることを確かめる。"""
        source = self._path(name)
        try:
            manifest: dict[str, Any] = json.loads((source / MANIFEST).read_text())
        except (OSError, ValueError) as error:
            raise BackupError("バックアップがありません") from error
        if manifest.get("service") != self._service:
            raise BackupError("このサービスのバックアップではありません")
        if manifest.get("format") not in READABLE_FORMATS:
            raise BackupError(NEWER)
        _verify(source, manifest)
        if manifest["schema_revision"] not in set(known_revisions):
            raise BackupError(NEWER)
        return manifest

    def restore(
        self, name: str, database: Path, store: ObjectStore, *, known_revisions: Iterable[str]
    ) -> Backup | None:
        """検証がすべて済んでから書き換える。退避したバックアップを返す。"""
        source = self._path(name)
        manifest = self.verify(name, known_revisions)
        # 証憑は追加されるだけなので、データベースより先に戻しても、今の帳簿に影響しない
        for file in manifest["files"]:
            if file.startswith("objects/"):
                with (source / file).open("rb") as body:
                    store.put(file.removeprefix("objects/"), body)
        saved = None
        if database.exists():
            saved = self.create(database, None, self.unused_name("before-restore"))
        database.parent.mkdir(parents=True, exist_ok=True)
        replacement = database.with_suffix(".restoring")
        shutil.copyfile(source / DATABASE, replacement)
        _sync(replacement)
        for suffix in ("-wal", "-shm"):
            database.with_name(database.name + suffix).unlink(missing_ok=True)
        os.replace(replacement, database)
        _sync_directory(database.parent)
        return saved


def _describe(name: str, manifest: dict[str, Any]) -> Backup:
    return Backup(
        name=name,
        created_at=manifest["created_at"],
        schema_revision=manifest["schema_revision"],
        has_objects=manifest["has_objects"],
        byte_size=manifest["byte_size"],
    )


def vacuum_into(database: Path, target: Path) -> None:
    connection = sqlite3.connect(database, autocommit=True)
    try:
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("VACUUM INTO ?", (str(target),))
    finally:
        connection.close()
    _sync(target)


def inspect(copy: Path) -> tuple[str, dict[str, str]]:
    """写しが壊れていないことを確かめ、スキーマの版と、証憑のハッシュを返す。"""
    connection = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
    try:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("データベースが壊れています")
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        objects = dict(connection.execute("SELECT object_key, sha256 FROM document"))
    finally:
        connection.close()
    return revision, objects


def _copy_object(
    store: ObjectStore, key: str, sha256: str, target: Path, previous: Path | None
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if previous and (previous / key).is_file() and _sha256(previous / key) == sha256:
        try:
            os.link(previous / key, target)
        except OSError:
            shutil.copyfile(previous / key, target)
        return
    try:
        with target.open("wb") as out:
            for chunk in store.read(key):
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
    except FileNotFoundError as error:
        raise BackupError("証憑のファイルが、保管場所にありません") from error
    except ObjectDamaged as error:
        raise BackupError("証憑のファイルが、保管場所で壊れています") from error


def _verify(directory: Path, manifest: dict[str, Any]) -> None:
    for file, sha256 in manifest["files"].items():
        path = (directory / file).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise BackupError("バックアップの内容が正しくありません")
        if not path.is_file() or _sha256(path) != sha256:
            raise BackupError("バックアップのファイルが、記録したハッシュと一致しません")


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _write_text(path: Path, text: str) -> None:
    path.write_text(text)
    _sync(path)


def _sync(path: Path) -> None:
    with path.open("rb+") as file:
        os.fsync(file.fileno())


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _remove_if_empty(path: Path) -> None:
    # 空でないときと、もう片方のサービスが先に消したとき
    with suppress(OSError):
        path.rmdir()
