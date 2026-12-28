"""バックアップの検査と復元のコマンド。サービスを止めた状態で、restore.sh から実行する。"""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from service_platform import zip_import
from service_platform.backup import BackupDirectory, BackupError
from service_platform.database import Database
from service_platform.migration import known_revisions
from service_platform.objectstore import ObjectStore, ObjectStoreUnavailable
from service_platform.zip_import import NotIncluded

USAGE = "使い方: list、check <名前>、restore <名前>、zip-check <ZIP>、zip-load <ZIP>"
# この ZIP に、自分のサービスの分が無い
NOT_INCLUDED = 3


class Restorable(Protocol):
    @property
    def backups(self) -> BackupDirectory: ...
    @property
    def database(self) -> Database: ...
    @property
    def store(self) -> ObjectStore: ...

    def stop(self) -> None: ...


def run(arguments: list[str], create: Callable[[], Restorable], migrations: Path) -> int:
    """終了コードを返す。restore で失敗したときは、今のデータを変えていない。"""
    match arguments:
        case ["list"]:
            services = create()
            for backup in services.backups.list():
                note = "" if backup.has_objects else "（データベースだけ）"
                print(f"  {backup.name}{note}")
            return 0
        case ["zip-check" | "zip-load" as command, path]:
            return _read_zip(command, Path(path), create().backups, migrations)
        case ["check" | "restore" as command, name]:
            services = create()
        case _:
            print(USAGE, file=sys.stderr)
            return 2
    revisions = known_revisions(migrations)
    try:
        if command == "check":
            manifest = services.backups.verify(name, revisions)
            _warn(services.backups.excluded_lines(name, manifest))
            return 0
        saved = services.backups.restore(
            name, services.database.path, services.store, known_revisions=revisions
        )
    except (BackupError, ObjectStoreUnavailable) as error:
        reason = error.title if isinstance(error, ObjectStoreUnavailable) else str(error)
        print(f"復元できませんでした。今のデータは変えていません: {reason}", file=sys.stderr)
        return 1
    finally:
        services.stop()
    if saved:
        print(f"復元の前のデータベースを {saved.name} に残しました")
    print("復元しました")
    return 0


def _read_zip(command: str, path: Path, backups: BackupDirectory, migrations: Path) -> int:
    """zip-load は、展開したバックアップの名前だけを、標準出力に書く。"""
    revisions = known_revisions(migrations)
    try:
        if command == "zip-check":
            part = zip_import.verify(path, backups.service, revisions)
        else:
            name, part = zip_import.load(path, backups, revisions)
            print(name)
    except NotIncluded:
        return NOT_INCLUDED
    except BackupError as error:
        print(f"今のデータは変えていません: {error}", file=sys.stderr)
        return 1
    # 証憑は、展開したバックアップの check で示す
    shown = [x for x in part.excluded if command == "zip-check" or x.file.role != "DOCUMENT"]
    _warn([*zip_import.describe(shown)])
    return 0


def _warn(lines: list[str]) -> None:
    if lines:
        print(f"次の {len(lines)} 件は入っていないので、戻りません", file=sys.stderr)
    for line in lines:
        print(f"  {line}", file=sys.stderr)
