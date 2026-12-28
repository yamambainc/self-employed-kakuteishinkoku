"""1 つの制約で守れない整合の検査。"""

from collections.abc import Callable

from books.store import integrity as store
from books.usecase.context import Context


def check(ctx: Context) -> dict[str, int]:
    """誤りの名前と件数。誤りが無ければ空。"""
    return store.check(ctx.connection)


def missing_files(ctx: Context, keys: Callable[[], set[str]]) -> int:
    """保管場所にファイルが無い証憑の数。"""
    return store.missing_files(ctx.connection, keys)
