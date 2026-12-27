"""e-Tax のスキーマの取込のコマンド。

使い方: python -m filing.schemas install [--stdin]
"""

import sys
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import BinaryIO

from filing.etax import procedures
from filing.etax.install import InstallError, download, install
from filing.settings import Settings

USAGE = "使い方: python -m filing.schemas install [--stdin]"


def main(
    arguments: list[str],
    root: Path,
    fetch: Callable[[], AbstractContextManager[BinaryIO]] = download,
) -> int:
    match arguments:
        case ["install"]:
            source = fetch
        case ["install", "--stdin"]:

            def source() -> AbstractContextManager[BinaryIO]:
                return nullcontext(sys.stdin.buffer)
        case _:
            print(USAGE, file=sys.stderr)
            return 2
    items = [p for group in procedures.load().values() for p in group]
    needed = [p for p in items if not procedures.installed(root, p)]
    if not needed:
        print("スキーマは取り込み済みです")
        return 0
    print("e-Tax のスキーマを取り込みます。数分かかることがあります", flush=True)
    try:
        with source() as body:
            wrong = install(root, needed, body)
    except (InstallError, OSError) as error:
        reason = str(error) if isinstance(error, InstallError) else type(error).__name__
        print(f"取り込めませんでした: {reason}", file=sys.stderr)
        return 1
    if wrong:
        print("次のファイルが、確かめてある版と違うか、ありません:", file=sys.stderr)
        for path in wrong:
            print(f"  {path}", file=sys.stderr)
        print("この手続のデータは作れません。転記の一覧は使えます", file=sys.stderr)
        return 1
    print("取り込みました")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], Settings.from_env().schema_dir))
