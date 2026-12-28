"""取込元と、取り込んだ明細の型。"""

from datetime import date
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output

from books.domain.statement import Direction, KindCode
from books.types.values import MAX_AMOUNT

Nature = Literal["LEDGER", "DETAIL"]


class ImportSourceInput(Input):
    name: str = Field(min_length=1, max_length=60)
    nature: Nature
    ledger_account_code: str | None = None
    parent_source_id: str | None = None
    # クレジットカードだけで指定する。省くと、最初の年分の帳簿の開始日にする
    booking_started_on: date | None = Field(default=None, strict=False)
    opened_on: date | None = Field(default=None, strict=False)
    closed_on: date | None = Field(default=None, strict=False)
    # 取込の応答の detected に入る値
    external_account_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    account_label: str | None = Field(default=None, max_length=3)

    @model_validator(mode="after")
    def _matches_nature(self) -> Self:
        if self.nature == "LEDGER":
            if not self.ledger_account_code:
                raise ValueError("口座やカードには、残高を持つ科目が要ります")
            if self.parent_source_id:
                raise ValueError("口座やカードには、親の取込元を指定できません")
        elif not self.parent_source_id or self.ledger_account_code or self.booking_started_on:
            raise ValueError("利用明細には、実際にお金が動く取込元だけを指定してください")
        return self


class ImportSourcePatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    opened_on: date | None = Field(default=None, strict=False)
    closed_on: date | None = Field(default=None, strict=False)
    # クレジットカードだけで変えられる。取り込んだ後は、早める方向だけに変えられる
    booking_started_on: date | None = Field(default=None, strict=False)


class Period(Output):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    start: date = Field(alias="from")
    end: date = Field(alias="to")


class ImportSource(Output):
    id: str
    name: str
    nature: Nature
    ledger_account_code: str | None
    ledger_account_name: str | None
    parent_source_id: str | None
    booking_started_on: date | None
    opened_on: date | None
    closed_on: date | None
    account_label: str | None
    has_imports: bool
    # 取引を作り始める日より前で、取引を作っていない明細
    before_booking_count: int
    # 取引を作り始める日以後で、取引になっていない明細。いつも 0 になる
    unbooked_count: int
    # 先月末までの、明細の無い期間
    missing_periods: list[Period]


class ImportSourceList(Output):
    items: list[ImportSource]


class StatementGap(Output):
    """年分の中の、明細の無い期間。前後の残高がつながる期間は含まない。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source_id: str
    source_name: str
    start: date = Field(alias="from")
    end: date = Field(alias="to")
    message: str
    # 取引が無かったと確かめるときに、残高の確認に送る額。確かめられない期間では空
    confirm_amount: int | None
    # 残高の確認で補えるか。前後の残高が違う期間は、明細を取り込むしかない
    can_confirm: bool


class StatementGapList(Output):
    items: list[StatementGap]


class BalanceConfirmationInput(Input):
    """残高を持たない形式の取込元の、利用者が確かめた残高。"""

    covered_from: date = Field(strict=False)
    as_of: date = Field(strict=False)
    # カードでは、まだ引き落とされていない額
    amount: int = Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.covered_from > self.as_of:
            raise ValueError("期間の終わりが、始まりより前です")
        return self


class BalanceConfirmation(BalanceConfirmationInput):
    id: str
    confirmed_at: str


class BalanceConfirmationList(Output):
    items: list[BalanceConfirmation]


class SourceLine(Output):
    id: str
    source_id: str
    source_name: str
    nature: Nature
    line_date: date
    direction: Direction
    amount: int
    balance_amount: int | None
    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None
    original_amount: str | None
    original_currency: str | None
    # まだ確定していない利用か
    is_pending: bool
    transaction_id: str | None
    # 承認番号で自動で結び付けたか
    is_auto_linked: bool
    excluded_reason: str | None
    origins: list[LineOrigin]


class LineOrigin(Output):
    """この明細が現れた、取込元のファイルと行。"""

    document_id: str
    file_name: str
    row_no: int


class SourceLinePage(paging.Page):
    items: list[SourceLine]


class SourceLineQuery(Input):
    nature: Nature | None = None
    source_id: str | None = None
    link: Literal["unlinked", "linked", "excluded"] | None = None
    date_from: date | None = None
    date_to: date | None = None
    q: str | None = None


class ExcludeInput(Input):
    reason: str = Field(min_length=1, max_length=200)
