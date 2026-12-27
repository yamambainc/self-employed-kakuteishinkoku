"""一覧の区切り。"""

import base64
import binascii
import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, tuple_

from service_platform.api import Output
from service_platform.problems import Problem

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class Page(Output):
    total: int
    next_cursor: str | None


def encode(values: Sequence[str | int]) -> str:
    return base64.urlsafe_b64encode(json.dumps(list(values)).encode()).decode()


def decode(cursor: str, length: int) -> list[str | int]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (binascii.Error, ValueError) as error:
        raise _invalid() from error
    if not isinstance(values, list) or len(values) != length:
        raise _invalid()
    if not all(isinstance(v, str) or (type(v) is int and abs(v) < 2**63) for v in values):
        raise _invalid()
    return values


def after(cursor: str | None, columns: Sequence[ColumnElement[Any]]) -> ColumnElement[bool] | None:
    """cursor の行より後ろだけに絞る条件。"""
    if cursor is None:
        return None
    return tuple_(*columns) > tuple_(*decode(cursor, len(columns)))


def _invalid() -> Problem:
    return Problem(
        400, "invalid_request", "cursor が正しくありません", [("/cursor", "不正な値です")]
    )
