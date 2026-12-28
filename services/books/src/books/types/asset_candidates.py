"""固定資産かもしれない経費の型。"""

from datetime import date

from pydantic import Field
from service_platform.api import Input, Output

from books.types.journal import EntryContent, EntryRef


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


class AssetEntryInput(Input):
    """固定資産の科目に変える仕訳。"""

    entry: EntryContent
    # 固定資産かもしれない経費の科目
    account_codes: list[str] = Field(min_length=1, max_length=100)


class AssetEntryLine(Output):
    account_code: str
    tax_category_code: str | None


class AssetEntry(Output):
    # 送った仕訳の行と同じ順
    lines: list[AssetEntryLine]
    # 事業で使う割合の万分率。家事の分を分けていなければ null
    business_share: int | None


class AssetCandidateList(Output):
    items: list[AssetCandidate]
