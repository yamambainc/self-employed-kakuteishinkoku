"""Alembic によるスキーマの更新。"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from service_platform.backup import BackupDirectory
from service_platform.database import Database


def _config(scripts: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(scripts).replace("%", "%%"))
    return config


def known_revisions(scripts: Path) -> set[str]:
    directory = ScriptDirectory.from_config(_config(scripts))
    return {r.revision for r in directory.walk_revisions()}


def current_revision(database: Database) -> str | None:
    with database.read() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def upgrade(database: Database, scripts: Path, backups: BackupDirectory) -> None:
    """最新の版にする。すでにデータがあるときは、直前にデータベースを写す。"""
    config = _config(scripts)
    database.path.parent.mkdir(parents=True, exist_ok=True)
    with database.write():
        pass
    current = current_revision(database)
    head = ScriptDirectory.from_config(config).get_current_head()
    if current == head:
        return
    if current is not None:
        if current not in known_revisions(scripts):
            raise RuntimeError("データベースが、このツールより新しい版で作られています")
        backups.create(database.path, None, backups.unused_name("before-migration"))
    with database.write() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
