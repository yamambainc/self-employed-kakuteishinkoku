"""値を入れた様式。様式の定義を読む側から、ファイルにする側へ渡す。"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

Format = Literal["AMOUNT", "TEXT", "CODE", "NUMBER", "RATE", "DATE", "YEAR", "MONTH", "DAY"]


@dataclass(frozen=True)
class FilledCell:
    label: str
    # .xtx の要素の名前
    tag: str
    format: Format
    # 値の名前。損益と貸借の行から求める欄では空
    name: str
    # 書かない欄では空
    value: Any


@dataclass(frozen=True)
class FilledRows:
    """繰り返しの明細。"""

    label: str
    tag: str
    # 欄の要素の名前ごとの、欄の名前
    labels: Mapping[str, str]
    rows: tuple[tuple[FilledCell, ...], ...]


@dataclass(frozen=True)
class FilledPage:
    title: str
    items: tuple[FilledCell | FilledRows, ...]


@dataclass(frozen=True)
class FilledForm:
    """この年分で使うページだけを持つ。"""

    title: str
    # 帳票の ID と版
    form: str
    version: int
    pages: tuple[FilledPage, ...]
