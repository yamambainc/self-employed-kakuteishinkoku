"""e-Tax のデータの型。"""

from typing import Literal

from service_platform.api import Output

type Kind = Literal["income-tax", "consumption-tax"]
type ClosingForm = Literal["GENERAL", "SIMPLIFIED"]


class EtaxProblem(Output):
    """データを作れない理由。field は、直す欄の名前。"""

    code: str
    field: str | None
    message: str


class EtaxCheck(Output):
    file_name: str
    procedure_version: str
    can_export: bool
    problems: list[EtaxProblem]
    # データに入れていない項目。e-Tax ソフトなどで入力する
    empty_fields: list[str]
    # 画面の値と違う形で入る欄
    notes: list[str]
