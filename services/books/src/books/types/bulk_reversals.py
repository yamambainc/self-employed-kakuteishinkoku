"""まとめた取り消しの型。"""

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import EntryRef, ReversalInput

# 1 つの要求で取り消す件数の上限。1 年分の仕訳をすべて選べる
MAX_ENTRIES = 5000


class BulkReversalTargets(Input):
    entry_ids: list[str] = Field(min_length=1, max_length=MAX_ENTRIES)


class BulkReversalInput(BulkReversalTargets, ReversalInput):
    pass


class ReversalObstacle(Output):
    """取り消せない仕訳と、その理由。"""

    entry_id: str
    entry_no: int
    code: str
    message: str
    # 請求や固定資産などが作った仕訳のとき、直す API のパス
    managed_by: str | None
    # 決済した仕訳が残るとき、その仕訳
    payments: list[EntryRef]


class ReversalCheck(Output):
    obstacles: list[ReversalObstacle]
    # 取り消せる仕訳を取り消すと、未仕訳に戻る取引の数
    transaction_count: int


class BulkReversalResult(Output):
    reversed_count: int
    # 未仕訳に戻った取引の数
    transaction_count: int
