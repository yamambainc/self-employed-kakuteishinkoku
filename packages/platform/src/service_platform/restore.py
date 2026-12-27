"""バックアップの検査と復元のコマンド。サービスを止めた状態で、restore.sh から実行する。"""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from service_platform.backup import BackupDirectory, BackupError
from service_platform.database import Database
from service_platform.migration import known_revisions
from service_platform.objectstore import ObjectStore, ObjectStoreUnavailable

USAGE = "使い方: list、check <名前>、restore <名前>"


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
        case ["check" | "restore" as command, name]:
            services = create()
        case _:
            print(USAGE, file=sys.stderr)
            return 2
    revisions = known_revisions(migrations)
    try:
        if command == "check":
            services.backups.verify(name, revisions)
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
