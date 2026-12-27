"""計算の根拠。計算の段階ごとに 1 つの Step を残す。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class RuleReference:
    """計算に使った税マスタの値と出典。"""

    code: str
    valid_from: date
    valid_to: date
    values: Mapping[str, int | str]
    source_title: str
    source_url: str


@dataclass(frozen=True)
class Step:
    formula: str
    inputs: Mapping[str, int | str]
    result: int
    rules: tuple[RuleReference, ...] = field(default=())
    target: str = ""
    """この段階が求める、結果の項目の名前。途中の段階では、その値を使う項目の名前。"""
