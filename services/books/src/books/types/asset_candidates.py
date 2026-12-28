"""固定資産かもしれない経費の型。"""

from datetime import date

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import EntryRef


class AssetReviewInput(Input):
    """固定資産でないと確かめた記録。"""

    reason: str = Field(min_length=1, max_length=200)


class AssetCandidate(Output):
    entry: EntryRef
    entry_date: date
    description: str
    account_code: str
    account_name: str
    # 境界額と比べた額。税抜経理では、仮払消費税を除く
    amount: int
    # この額以上なら、固定資産かを確かめる
    limit_amount: int


class AssetCandidateList(Output):
    items: list[AssetCandidate]
