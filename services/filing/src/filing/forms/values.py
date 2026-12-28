"""様式の欄に入れる値の、共通の形と書き方。"""

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from filing.types.inputs import FamilyInput

type Value = int | str | date | Decimal | None

# 中小事業者の少額減価償却資産の特例
SPECIAL_PROVISION = "措法28の2"


def flag(is_on: object) -> int | None:
    return 1 if is_on else None


def sum_of(rows: Iterable[Mapping[str, Any]], names: Iterable[str]) -> dict[str, int]:
    found = list(rows)
    return {name: sum(r[name] or 0 for r in found) for name in names}


def relation(member: FamilyInput) -> str:
    return member.relation_name or ("配偶者" if member.relation == "SPOUSE" else "")
