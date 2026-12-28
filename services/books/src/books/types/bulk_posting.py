"""まとめた仕訳の型。"""

from datetime import date
from typing import Literal, Self

from arithmetic import Ratio
from pydantic import Field, model_validator
from service_platform.api import Input, Output

from books.domain.statement import Direction
from books.types.asset_candidates import AssetReviewInput
from books.types.journal import EntryRef, InvoiceStatus, Side
from books.types.posting_rules import PostingRule
from books.types.screening import Obstacle
from books.types.withholding import WithholdingGuess

# 1 つの要求で確定する件数の上限。1 つのトランザクションの長さを抑える
MAX_TRANSACTIONS = 500

# まとめる手がかり。相手の名前か、相手の名前が無いときの、全く同じ摘要
type GroupBy = Literal["NAME", "DESCRIPTION"]


class TransactionGroup(Output):
    """相手の名前か摘要と、入金か出金かが同じ、未仕訳の取引。"""

    by: GroupBy
    # NAME では正規化した名前、DESCRIPTION では摘要
    name: str
    # 画面に出す名前。最も新しい明細のもの
    title: str
    direction: Direction
    count: int
    total_amount: int
    first_date: date
    last_date: date


class TransactionGroupList(Output):
    items: list[TransactionGroup]
    # 相手の名前も摘要も無いので、まとめられない取引の件数
    unnamed_count: int


class GroupedTransaction(Output):
    id: str
    line_date: date
    amount: int
    description: str | None
    source_name: str
    # まとめて仕訳できない理由。できるなら空
    obstacle: Obstacle | None
    # 源泉徴収された後の報酬の額になりうるとき、もとの請求の額
    withholding: WithholdingGuess | None


class GroupTemplate(Output):
    """仕訳の内容の初めの候補。"""

    reason_detail: str
    account_code: str
    partner_id: str | None
    tax_category_code: str | None
    # 仕訳ルールで決めた摘要。過去の仕訳の摘要は、その取引だけの内容がありうるので使わない
    description: str | None


class GroupDetail(Output):
    # 古い順に、上限まで
    items: list[GroupedTransaction]
    total: int
    template: GroupTemplate | None
    # 名前か別名が一致する取引先
    partner_id: str | None


class BulkRuleInput(Input):
    # 今後の取込で、確かめずに確定するか。偽なら、候補に出すだけにする
    auto_post: bool


class BulkPostingInput(Input):
    transaction_ids: list[str] = Field(min_length=1, max_length=MAX_TRANSACTIONS)
    account_code: str
    partner_id: str | None = None
    # 省くと、科目の既定の税区分を使う
    tax_category_code: str | None = None
    invoice_status: InvoiceStatus | None = None
    # 省くと、取引ごとの相手の名前を使う
    description: str | None = Field(default=None, max_length=200)
    # 事業で使う割合。省くと、登録してある割合を使う
    business_num: int | None = Field(default=None, gt=0, le=1_000_000)
    business_den: int | None = Field(default=None, gt=0, le=1_000_000)
    # この相手の仕訳ルールも作るとき
    rule: BulkRuleInput | None = None
    # 額の大きい経費を、固定資産でないと確かめたとき
    asset_review: AssetReviewInput | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.transaction_ids)) != len(self.transaction_ids):
            raise ValueError("同じ取引が 2 回あります")
        if (self.business_num is None) != (self.business_den is None):
            raise ValueError("割合の分子と分母を、両方とも送ってください")
        if self.business_num and self.business_den and self.business_num > self.business_den:
            raise ValueError("事業で使う割合は、100% までにしてください")
        return self

    @property
    def ratio(self) -> Ratio | None:
        if self.business_num is None or self.business_den is None:
            return None
        return Ratio(self.business_num, self.business_den)


class BulkLine(Output):
    side: Side
    account_name: str
    amount: int
    tax_category_name: str | None
    invoice_status: InvoiceStatus | None


class BulkEntry(Output):
    transaction_id: str
    entry: EntryRef
    entry_date: date
    description: str
    lines: list[BulkLine]


class BulkPostingResult(Output):
    items: list[BulkEntry]
    rule: PostingRule | None
