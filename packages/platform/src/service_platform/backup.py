"""1 つのサービスの、データベースと証憑のバックアップと復元。

ディレクトリの形は docs/design/system/backup.md に書く。
"""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from export_contract import Reason

from service_platform.clock import JST, now_utc
from service_platform.objectstore import ObjectDamaged, ObjectStore, ObjectStoreUnavailable

NAME = re.compile(r"[0-9]{8}-[0-9]{6}(?:-[a-z][a-z-]*)?")
DATABASE = "database.sqlite"
MANIFEST = "manifest.json"
MONTHLY = "monthly"
# 書式を変えたら番号を上げ、前の番号も読めるままにする
FORMAT = 1
# 除いた証憑があるときの版。前の版のツールが、欠けたものを、何も言わずに戻さないようにする
FORMAT_WITH_EXCLUDED = 2
READABLE_FORMATS = (1, 2)
UNWRITABLE = "バックアップの置き場に書き込めません。空き容量と権限を確かめてください"
NEWER = "新しい版のツールで作ったバックアップです。ツールを更新してください"


logger = logging.getLogger(__name__)


class BackupError(Exception):
    """利用者に見せてよい理由を持つ。"""


@dataclass(frozen=True)
class ExcludedObject:
    """どこにも正しいファイルが無く、バックアップに入れられなかった証憑。"""

    object_key: str
    reason: Reason
    # このファイルを指す、証憑の行
    document_ids: tuple[str, ...]


@dataclass(frozen=True)
class Backup:
    name: str
    created_at: str
    schema_revision: str
    # 証憑のファイルも入っているか。復元の直前の退避などでは、データベースだけになる
    has_objects: bool
    byte_size: int
    excluded: tuple[ExcludedObject, ...] = ()
    # このときに保管場所のファイルを直した、証憑の object_key。取った直後だけ分かる
    repaired: tuple[str, ...] = ()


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
    excluded: tuple[ExcludedObject, ...] = ()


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
        # 証憑も含めて取った後の処理。どの経路で取っても動くように、ここで受け取る
        self.after: Callable[[Backup], None] | None = None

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

    def excluded_lines(self, name: str, manifest: dict[str, Any]) -> list[str]:
        """復元しても戻らない証憑の説明。"""
        excluded = _describe(name, manifest).excluded
        return [*excluded_lines(self._path(name), excluded)] if excluded else []

    def object_directories(self) -> list[Path]:
        """証憑も含むバックアップの、証憑の置き場。新しい順。"""
        return [self._path(b.name) / "objects" for b in self._with_objects()]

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

    def create(
        self,
        database: Path,
        store: ObjectStore | None,
        name: str,
        *,
        is_thorough: bool = False,
    ) -> Backup:
        """store を省くと、データベースだけを写す。

        is_thorough では、前回から写した証憑も、保管場所のファイルを読んで確かめる。
        """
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
            excluded: tuple[ExcludedObject, ...] = ()
            repaired: tuple[str, ...] = ()
            if store is not None:
                excluded, repaired = self._copy_objects(
                    store, objects, partial, is_thorough=is_thorough
                )
                left_out = {x.object_key for x in excluded}
                files |= {f"objects/{k}": h for k, h in objects.items() if k not in left_out}
            manifest = {
                **_excluded_fields(excluded),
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
        made = replace(_describe(name, manifest), repaired=repaired)
        if store is not None and self.after:
            try:
                self.after(made)
            except Exception as error:
                # バックアップは取れているので、失敗にしない
                logger.warning("could not finish after the backup: %s", type(error).__name__)
        return made

    def has(self, name: str) -> bool:
        return self._path(name).exists()

    def load(self, name: str, content: Content, created_at: str) -> None:
        """ほかの書式から、同じ名前と内容の 1 回分を作る。すでにあれば、検査だけをする。"""
        target = self._path(name)
        files = {DATABASE: content.database}
        files |= {f"objects/{key}": source for key, source in (content.objects or {}).items()}
        manifest = {
            **_excluded_fields(content.excluded),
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

    def latest_with_objects(self) -> Backup | None:
        """証憑も含む、最後のもの。"""
        return next(self._with_objects(), None)

    def _with_objects(self) -> Iterator[Backup]:
        """新しい順。1 つずつ読むので、最後のものだけなら、ほかの一覧を読まない。"""
        for path in sorted(self._root.glob(f"*/{self._service}/{MANIFEST}"), reverse=True):
            yield from (b for b in self.list(path.parent.parent.name) if b.has_objects)

    def _copy_objects(
        self, store: ObjectStore, objects: dict[str, str], partial: Path, *, is_thorough: bool
    ) -> tuple[tuple[ExcludedObject, ...], tuple[str, ...]]:
        """証憑を写し、どこにも正しいファイルが無いものと、保管場所を直したものを返す。"""
        stored = _stored_keys(store)
        repairer = Repairer(self, store)
        latest = self.latest_with_objects()
        previous = self._path(latest.name) / "objects" if latest else None
        broken: dict[str, Reason] = {}
        for key, sha256 in objects.items():
            target = partial / "objects" / key
            target.parent.mkdir(parents=True, exist_ok=True)
            if previous and _is_same(previous / key, sha256):
                _link(previous / key, target)
                is_missing = stored is not None and key not in stored
                if is_missing or (is_thorough and not store.is_intact(key, sha256)):
                    repairer.write(key, target)
                continue
            try:
                _write(target, store.load(key, sha256))
            except (FileNotFoundError, ObjectDamaged) as error:
                if source := repairer.repair(key, sha256):
                    _link(source, target)
                else:
                    broken[key] = reason_of(error)
        ids = _document_ids(partial / DATABASE, broken)
        excluded = tuple(ExcludedObject(key, reason, ids[key]) for key, reason in broken.items())
        return excluded, tuple(repairer.repaired)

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
        excluded=tuple(
            ExcludedObject(x["object_key"], x["reason"], tuple(x["document_ids"]))
            for x in manifest.get("excluded", ())
        ),
    )


def _excluded_fields(excluded: Iterable[ExcludedObject]) -> dict[str, Any]:
    """除いた証憑が無ければ、前の版のツールでも読める書式にする。"""
    found = [
        {"object_key": x.object_key, "reason": x.reason, "document_ids": [*x.document_ids]}
        for x in excluded
    ]
    return {"format": FORMAT_WITH_EXCLUDED, "excluded": found} if found else {"format": FORMAT}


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


def excluded_lines(directory: Path, excluded: Iterable[ExcludedObject]) -> Iterator[str]:
    """除いた証憑を、利用者が見分けられる形にする。値は、写したデータベースから読む。"""
    reasons = {"MISSING": "保管場所に無かった", "DAMAGED": "壊れていた"}
    connection = sqlite3.connect(f"file:{directory / DATABASE}?mode=ro", uri=True)
    try:
        for item in excluded:
            for id_ in item.document_ids:
                name, day, amount, voided_at = connection.execute(
                    "SELECT file_name, transaction_date, amount, voided_at "
                    "FROM document WHERE id = ?",
                    (id_,),
                ).fetchone()
                price = None if amount is None else f"{amount:,} 円"
                mark = "無効にした証憑" if voided_at else None
                known = "、".join(x for x in (name, day, price, mark) if x)
                yield f"{known}（取ったときに、{reasons[item.reason]}）"
    finally:
        connection.close()


class Repairer:
    """壊れた証憑の、保管場所のファイルを、バックアップの正しいファイルで直す。"""

    def __init__(self, backups: BackupDirectory, store: ObjectStore) -> None:
        self._backups = backups
        self._store = store
        self._sources: list[Path] | None = None
        # 直した証憑の object_key
        self.repaired: list[str] = []

    def repair(self, key: str, sha256: str) -> Path | None:
        """新しいバックアップから順に探す。どこにも無ければ None。"""
        if self._sources is None:
            # 一覧は、壊れたものが見つかったときに、1 回だけ読む
            self._sources = self._backups.object_directories()
        source = next((p / key for p in self._sources if _is_same(p / key, sha256)), None)
        if source:
            self.write(key, source)
        return source

    def write(self, key: str, source: Path) -> None:
        with source.open("rb") as body:
            self._store.put(key, body)
        self.repaired.append(key)


def reason_of(error: FileNotFoundError | ObjectDamaged) -> Reason:
    return "MISSING" if isinstance(error, FileNotFoundError) else "DAMAGED"


def _stored_keys(store: ObjectStore) -> set[str] | None:
    """接続できなければ None。新しい証憑が無ければ、保管場所を読まずに取れるため。"""
    try:
        return store.keys()
    except ObjectStoreUnavailable:
        return None


def _document_ids(copy: Path, keys: Iterable[str]) -> dict[str, tuple[str, ...]]:
    connection = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
    try:
        return {
            key: tuple(
                id_
                for (id_,) in connection.execute(
                    "SELECT id FROM document WHERE object_key = ? ORDER BY id", (key,)
                )
            )
            for key in keys
        }
    finally:
        connection.close()


def _is_same(path: Path, sha256: str) -> bool:
    try:
        return _sha256(path) == sha256
    except OSError:
        return False


def _link(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def _write(target: Path, content: bytes) -> None:
    with target.open("wb") as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())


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
