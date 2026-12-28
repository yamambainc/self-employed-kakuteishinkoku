"""取込の型。"""

from typing import Literal

from service_platform import paging
from service_platform.api import Output

from books.types.sources import Period


class ImportResult(Output):
    """dry_run では import_id が空になる。"""

    import_id: str | None
    format: str
    format_name: str
    source_id: str
    source_name: str
    period: Period
    checks: list[Literal["BALANCE", "COUNT", "TOTAL"]]
    new_count: int
    duplicate_count: int
    # 取り込み済みの明細のうち、空だった店名や摘要を補ったもの
    filled_count: int
    auto_posted_count: int
    # 承認番号で、支払いに自動で結び付けた利用明細
    auto_linked_count: int
    # 確定していない利用。確定した後のファイルを取り込むと、置き換わる
    pending_count: int
    # 新しい明細のうち、取引を作り始める日より前で、取引を作らないもの
    before_booking_count: int
    missing_periods: list[Period]


class ImportRecord(Output):
    id: str
    imported_at: str
    source_id: str
    source_name: str
    format: str
    file_name: str
    document_id: str
    period: Period
    new_count: int
    duplicate_count: int


class ImportPage(paging.Page):
    items: list[ImportRecord]
