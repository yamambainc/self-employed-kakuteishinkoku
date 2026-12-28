"""環境変数から読む設定。"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    books_url: str
    filing_url: str

    @staticmethod
    def from_env() -> Settings:
        env = os.environ
        return Settings(
            books_url=env.get("BOOKS_URL", "http://books:8000"),
            filing_url=env.get("FILING_URL", "http://filing:8000"),
        )
