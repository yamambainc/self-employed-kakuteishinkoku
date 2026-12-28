"""1 件ずつ確かめて仕訳する理由の型。"""

from typing import Literal

from service_platform.api import Output

ObstacleCode = Literal[
    "ALREADY_POSTED",
    "MERGED",
    "REFUND",
    "CORRECTION",
    "YEAR_NOT_OPEN",
    "EXISTING_ENTRY",
    "TRANSFER",
    "PAYABLE",
    "RECEIVABLE",
]


class Obstacle(Output):
    """1 件ずつ確かめて仕訳する理由。"""

    code: ObstacleCode
    message: str
