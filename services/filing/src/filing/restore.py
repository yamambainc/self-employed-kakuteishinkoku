"""申告のバックアップの検査と復元。"""

import sqlite3
import sys
from pathlib import Path

from service_platform.backup import BackupDirectory
from service_platform.restore import run

from filing.services import MIGRATIONS, SERVICE, Services
from filing.settings import Settings


def missing_closings(filing: Path, books: Path) -> list[int]:
    """取り込んだ決算のうち、決算のバックアップに同じ内容の版が無い年分。"""
    with sqlite3.connect(f"file:{filing}?mode=ro", uri=True) as c:
        imported = c.execute(
            "SELECT y.year, i.snapshot_id, i.content_sha256 FROM filing_year y "
            "JOIN closing_import i ON i.id = y.active_import_id WHERE i.kind = 'FINAL' "
            "ORDER BY y.year"
        ).fetchall()
    with sqlite3.connect(f"file:{books}?mode=ro", uri=True) as c:
        known = set(c.execute("SELECT id, content_sha256 FROM closing_snapshot"))
    return [year for year, *version in imported if tuple(version) not in known]


def main(arguments: list[str]) -> int:
    settings = Settings.from_env()
    match arguments:
        case ["check-pair", name]:
            years = missing_closings(
                BackupDirectory(settings.backup_dir, SERVICE).database(name),
                BackupDirectory(settings.backup_dir, "books").database(name),
            )
            for year in years:
                print(f"{year} 年分の申告が取り込んだ決算は、このバックアップの決算にありません")
            return 3 if years else 0
        case _:
            return run(arguments, lambda: Services.create(settings), MIGRATIONS)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
