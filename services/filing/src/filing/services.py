"""起動の処理と、API が使う道具の組。"""

import logging
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from export_contract import File
from service_platform import export, losses, migration
from service_platform.backup import Backup, BackupDirectory
from service_platform.database import Database
from service_platform.monthly import MonthlyBackup
from service_platform.objectstore import ObjectStore, ObjectStoreUnavailable
from sqlalchemy import MetaData

from filing.books_client import BooksClient, HttpTransport
from filing.settings import Settings
from filing.store import integrity, schema, tax, years
from filing.usecase import exports
from filing.usecase.context import Context
from filing.usecase.resources import Resources

logger = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).parent / "migrations"
SERVICE = "filing"


@dataclass
class Services(Resources):
    # 起動時の検査で見つかった誤りと件数
    problems: dict[str, int] = field(default_factory=dict)
    metadata: MetaData = schema.metadata
    monthly: MonthlyBackup = field(init=False)

    def __post_init__(self) -> None:
        self.backups.after = self._after_backup
        self.monthly = MonthlyBackup(self.backups, self._has_years, self._back_up)

    @staticmethod
    def create(
        settings: Settings, store: ObjectStore | None = None, books: BooksClient | None = None
    ) -> Services:
        return Services(
            database=Database(settings.database_path),
            store=store
            or ObjectStore(
                endpoint=settings.s3_endpoint,
                bucket=settings.s3_bucket,
                access_key=settings.s3_access_key,
                secret_key=settings.s3_secret_key,
            ),
            backups=BackupDirectory(settings.backup_dir, SERVICE),
            books=books or BooksClient(HttpTransport(settings.books_url)),
            schema_dir=settings.schema_dir,
        )

    def start(self) -> None:
        self.backups.remove_partial()
        export.remove_copies(self.database.path)
        migration.upgrade(self.database, MIGRATIONS, self.backups)
        with self.database.write() as connection:
            tax.load(connection)
        self.problems = self.inspect()
        if self.problems:
            logger.error("integrity problems: %s", self.problems)

    def inspect(self) -> dict[str, int]:
        with self.database.read() as connection:
            problems = integrity.check(connection)
            try:
                missing = integrity.missing_files(connection, self.store.keys)
            except ObjectStoreUnavailable:
                logger.warning("object store is unavailable; skipped the document file check")
            else:
                if missing:
                    problems["missing_document_file"] = missing
        return problems

    def documents(self) -> list[File]:
        """無効にしたものも含む、すべての証憑。"""
        with self.database.read() as connection:
            return exports.listing(Context(connection, "system")).documents

    def _has_years(self) -> bool:
        with self.database.read() as connection:
            return years.exists(connection)

    def _back_up(self, name: str) -> None:
        # 手動や締めのときより時間がかかるが、利用者を待たせないので、保管場所も全部確かめる
        self.backups.create(self.database.path, self.store, name, is_thorough=True)

    def _after_backup(self, made: Backup) -> None:
        if made.repaired:
            losses.finish_repair(self.database, self.metadata, made.repaired)
        self.problems = self.inspect()

    def finish_repair(self, object_keys: Collection[str]) -> None:
        """保管場所のファイルを直した後の処理。検査の誤りも、次の検査を待たずに消す。"""
        if object_keys:
            losses.finish_repair(self.database, self.metadata, object_keys)
            self.problems = self.inspect()

    def stop(self) -> None:
        self.monthly.stop()
        self.database.dispose()
