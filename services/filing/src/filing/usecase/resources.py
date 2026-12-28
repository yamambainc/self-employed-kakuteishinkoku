"""トランザクションの外でも動く操作に渡す、データベースや保管場所の組。"""

from dataclasses import dataclass
from pathlib import Path

from service_platform.backup import BackupDirectory
from service_platform.database import Database
from service_platform.objectstore import ObjectStore

from filing.books_client import BooksClient


@dataclass
class Resources:
    database: Database
    store: ObjectStore
    backups: BackupDirectory
    books: BooksClient
    # 取り込んだ e-Tax のスキーマの置き場
    schema_dir: Path
