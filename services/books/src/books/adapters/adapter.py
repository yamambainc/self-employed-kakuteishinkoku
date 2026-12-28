"""アダプタが持つもの。1 つの形式を、1 つのオブジェクトで表す。"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from books.domain.statement import Nature, Statement


class Match(StrEnum):
    """ファイルが、この形式か。"""

    YES = "YES"
    # 見出しが無いなどで、断定できない。利用者が選ぶ
    MAYBE = "MAYBE"
    NO = "NO"


@dataclass(frozen=True)
class Adapter(ABC):
    """結果は、受け取ったバイト列だけから決める。データベース、時刻、設定は見ない。"""

    # 画面に出す名前
    label: str
    nature: Nature

    @abstractmethod
    def detect(self, content: bytes) -> Match:
        """この形式か。どんなバイト列を受け取っても、例外を出さない。"""

    @abstractmethod
    def parse(self, content: bytes) -> Statement:
        """明細を古い順に返す。1 行でも読めなければ、InvalidFile を出す。"""
