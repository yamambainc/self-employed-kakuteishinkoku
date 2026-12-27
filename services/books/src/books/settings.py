"""環境変数から読む設定。"""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_path: Path
    backup_dir: Path
    s3_endpoint: str
    s3_bucket: str
    s3_access_key: str = field(repr=False)
    s3_secret_key: str = field(repr=False)

    @staticmethod
    def from_env() -> Settings:
        env = os.environ
        return Settings(
            database_path=Path(env.get("BOOKS_DATABASE", "/data/books.sqlite")),
            backup_dir=Path(env.get("BACKUP_DIR", "/backup")),
            s3_endpoint=env.get("S3_ENDPOINT", "http://objectstore:7070"),
            s3_bucket=env.get("BOOKS_BUCKET", "books"),
            s3_access_key=env.get("S3_ACCESS_KEY", ""),
            s3_secret_key=env.get("S3_SECRET_KEY", ""),
        )
