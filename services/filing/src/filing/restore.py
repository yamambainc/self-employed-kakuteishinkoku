"""バックアップから復元する。サービスを止めた状態で、restore.sh から実行する。"""

import sys

from service_platform.backup import BackupDirectory, BackupError
from service_platform.migration import known_revisions
from service_platform.objectstore import ObjectStoreUnavailable

from filing.services import MIGRATIONS, SERVICE, Services
from filing.settings import Settings


def main(arguments: list[str]) -> int:
    settings = Settings.from_env()
    backups = BackupDirectory(settings.backup_dir, SERVICE)
    if len(arguments) != 1:
        print("使い方: restore.sh <バックアップの名前>", file=sys.stderr)
        for backup in backups.list():
            note = "" if backup.has_objects else "（データベースだけ）"
            print(f"  {backup.name}{note}", file=sys.stderr)
        return 2
    services = Services.create(settings)
    try:
        saved = services.backups.restore(
            arguments[0],
            settings.database_path,
            services.store,
            known_revisions=known_revisions(MIGRATIONS),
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
