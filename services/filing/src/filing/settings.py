"""環境変数から読む設定。"""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_path: Path
    backup_dir: Path
    books_url: str
    s3_endpoint: str
    s3_bucket: str
    s3_access_key: str = field(repr=False)
    s3_secret_key: str = field(repr=False)
    # 取り込んだ e-Tax のスキーマの置き場
    schema_dir: Path = Path("/etax-schema")

    @staticmethod
    def from_env() -> Settings:
        env = os.environ
        return Settings(
            database_path=Path(env.get("FILING_DATABASE", "/data/filing.sqlite")),
            backup_dir=Path(env.get("BACKUP_DIR", "/backup")),
            books_url=env.get("BOOKS_URL", "http://books:8000"),
            s3_endpoint=env.get("S3_ENDPOINT", "http://objectstore:7070"),
            s3_bucket=env.get("FILING_BUCKET", "filing"),
            s3_access_key=env.get("S3_ACCESS_KEY", ""),
            s3_secret_key=env.get("S3_SECRET_KEY", ""),
            schema_dir=Path(env.get("ETAX_SCHEMA_DIR", "/etax-schema")),
        )
