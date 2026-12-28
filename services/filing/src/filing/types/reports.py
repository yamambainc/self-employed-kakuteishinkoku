"""申告の書類の型。"""

from typing import Literal

from service_platform.api import Output

from filing.types.calculation import FilingNotice

Report = Literal[
    "blue-return", "income-expense-statement", "income-tax-return", "consumption-tax-return"
]
State = Literal["PREVIEW", "FINAL"]


class SavedReport(Output):
    report: Report
    name: str
    # 確定したときに保存した控え。確定の前と、保存に失敗したときは空
    document_id: str | None


class EtaxStatus(Output):
    """保存したデータ。"""

    document_id: str | None
    procedure_version: str | None
    # 今日受け付けている版と、今の申告情報で作ったものか
    is_current: bool


class NotMade(Output):
    name: str
    reason: str


class ConsumptionTaxReport(Output):
    """消費税の申告書と付表。所得税の書類とは別に、出力できるかを決める。"""

    name: str
    # 申告を確定したときに保存した控え
    document_id: str | None
    etax: EtaxStatus
    # 作れない理由
    blocked: list[FilingNotice]
    not_made: list[NotMade]
    # 税務署に確かめる点
    notices: list[str]


class ReportList(Output):
    state: State
    finalized_at: str | None
    reports: list[SavedReport]
    # 所得税の e-Tax のデータ。確定の前は空
    etax: EtaxStatus | None
    # 書類を出力できない理由
    blocked: list[FilingNotice]
    # この年分で要るが、このツールでは作らない書類。計算できないうちは空
    not_made: list[NotMade]
    # 免税の年分では空
    consumption_tax: ConsumptionTaxReport | None


class Line(Output):
    """書類の 1 つの欄。"""

    code: str
    label: str
    # 表示する文字。空の欄は、空の文字列
    text: str
    # e-Tax ソフトなどに写すための、区切りの無い文字
    copy_text: str
    is_amount: bool
    is_total: bool


class RenderedPage(Output):
    title: str
    lines: list[Line]


class Transcription(Output):
    report: Report
    title: str
    year: int
    state: State
    pages: list[RenderedPage]
