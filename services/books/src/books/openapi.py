"""OpenAPI の定義を標準出力に書く。画面の型の生成に使う。"""

import json
import sys

from books.app import create_app
from books.settings import Settings


def main() -> None:
    json.dump(create_app(Settings.from_env()).openapi(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
