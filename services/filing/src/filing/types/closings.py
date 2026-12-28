"""取り込んだ決算の型。"""

from typing import Literal, Self

import closing_contract as contract
from pydantic import model_validator
from service_platform.api import Input, Output

Kind = Literal["FINAL", "TRIAL"]
Status = Literal[
    "NOT_IMPORTED",
    "UP_TO_DATE",
    "UP_TO_DATE_SAME_CONTENT",
    "NEWER_AVAILABLE",
    "WITHDRAWN",
    "NOT_FOUND",
    "TRIAL_CURRENT",
    "TRIAL_OUTDATED",
    "FINAL_AVAILABLE",
    "UNKNOWN",
]


class ClosingFigures(Output):
    """取り込む前に比べる金額。"""

    revenue_amount: int
    expense_amount: int
    income_before_deductions_amount: int
    withheld_amount: int


class ImportedClosing(Output):
    id: str
    year: int
    kind: Kind
    snapshot_id: str | None
    revision: int | None
    # 決算を締めた日時。試算では空
    snapshot_created_at: str | None
    imported_at: str
    content_sha256: str
    return_type: contract.ReturnType
    consumption_tax_method: Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]
    tax_accounting: Literal["INCLUDED", "EXCLUDED"]
    figures: ClosingFigures
    # 試算で、登録したものとみなした仕訳と、残っている作業
    trial_notes: list[str]


class Available(Output):
    kind: Kind
    snapshot_id: str | None
    revision: int | None
    created_at: str | None


class ClosingStatus(Output):
    imported: ImportedClosing | None
    status: Status
    # 決算サービスの現在の版。締めていないか、接続できなければ空
    available: Available | None


class ImportInput(Input):
    kind: Kind
    snapshot_id: str | None = None

    @model_validator(mode="after")
    def _version(self) -> Self:
        if (self.kind == "FINAL") != (self.snapshot_id is not None):
            raise ValueError("確定した決算では、取り込む版を指定してください")
        return self


class ImportResult(Output):
    """取り込んだ（dry_run では、取り込む）決算と、今の決算。"""

    closing: ImportedClosing
    before: ImportedClosing | None
    # やり直しが要る確認
    invalidated: list[str]
