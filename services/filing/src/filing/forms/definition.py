"""様式の定義の読み込みと検査。

欄と値の対応は definitions の YAML に書く。形の決まりは docs/design/filing/output/forms.md に書く。
"""

from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Final, Literal, Self

import closing_contract as contract
import yaml
from pydantic import BaseModel, ConfigDict, model_validator

DIRECTORY = Path(__file__).parent / "definitions"
Report = Literal[
    "blue-return", "income-expense-statement", "income-tax-return", "consumption-tax-return"
]
Format = Literal["AMOUNT", "TEXT", "CODE", "NUMBER", "RATE", "DATE", "YEAR", "MONTH", "DAY"]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Cell(Part):
    """1 つの欄。値の場所は、value、lines、opening、closing のどれか 1 つで書く。"""

    label: str
    tag: str
    code: str = ""
    format: Format = "AMOUNT"
    # 値の名前。usecase/form_values.py が作る
    value: str | None = None
    # 損益の report_line。2 つ以上なら合計する
    lines: tuple[str, ...] = ()
    # 貸借の report_line の、期首と期末の残高
    opening: str | None = None
    closing: str | None = None
    # 値が無ければ、確定版の出力を止める
    required: bool = False
    # 合計の欄。0 円でも 0 と書く
    total: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if sum(map(bool, (self.value, self.lines, self.opening, self.closing))) != 1:
            raise ValueError(f"{self.label} の値の場所を 1 つだけ書く")
        if self.value is None and self.format != "AMOUNT":
            raise ValueError(f"{self.label} は金額の欄にする")
        return self


class Rows(Part):
    """繰り返しの明細。max は、様式 1 枚の行の数。"""

    label: str
    tag: str
    rows: str
    max: int
    fields: tuple[Cell, ...]


class Page(Part):
    title: str
    # この名前の値があるときだけ使うページ
    when: str | None = None
    items: tuple[Cell | Rows, ...]


class Form(Part):
    report: Report
    title: str
    form: str
    version: int
    year_from: int
    year_to: int = 9999
    without_balance: bool = False
    pages: tuple[Page, ...]

    def cells(self) -> Iterator[Cell]:
        for page in self.pages:
            for item in page.items:
                if isinstance(item, Rows):
                    yield from item.fields
                else:
                    yield item

    def tags(self) -> set[str]:
        groups = {i.tag for p in self.pages for i in p.items if isinstance(i, Rows)}
        return groups | {c.tag for c in self.cells()}


@cache
def load() -> tuple[Form, ...]:
    """すべての定義。誤りがあれば、起動のときに止める。"""
    forms = tuple(
        Form.model_validate(yaml.safe_load(path.read_text("utf8")), strict=False)
        for path in sorted(DIRECTORY.glob("*.yaml"))
    )
    if problems := find_problems(forms):
        raise ValueError("、".join(problems))
    return forms


_RETURN_TYPES: Final[dict[str, contract.ReturnType]] = {
    "blue-return": "BLUE",
    "income-expense-statement": "WHITE",
}
_BALANCE = ("ASSET", "LIABILITY", "EQUITY")


def find_problems(forms: tuple[Form, ...]) -> list[str]:
    """年分の重なりと、決算書の行の割り当ての漏れ。"""
    problems = []
    for i, a in enumerate(forms):
        for b in forms[i + 1 :]:
            if a.form == b.form and a.year_from <= b.year_to and b.year_from <= a.year_to:
                problems.append(f"{a.form} の年分が重なっている")
    for form in forms:
        return_type = _RETURN_TYPES.get(form.report)
        if return_type is None:
            continue
        used = {line for c in form.cells() for line in c.lines}
        used |= {line for c in form.cells() for line in (c.opening, c.closing) if line}
        rows = " ".join(i.rows for p in form.pages for i in p.items if isinstance(i, Rows))
        for name, line in contract.REPORT_LINES.items():
            if contract.destination(name, return_type) != name:
                continue
            if line.category in _BALANCE and form.without_balance:
                continue
            is_placed = _EXTRA_ROWS[name] in rows if line.is_extra else name in used
            if not is_placed:
                problems.append(f"{form.report} に {name} の欄が無い")
        problems += [
            f"{form.report} の {name} は、決算書の行の一覧に無い"
            for name in sorted(used - set(contract.REPORT_LINES))
        ]
    return problems


_EXTRA_ROWS = {
    "EXPENSE_EXTRA": "extra.EXPENSE_EXTRA",
    "ASSET_EXTRA": "balance.ASSET_EXTRA",
    "LIABILITY_EXTRA": "balance.liabilities_upper",
}


def find(report: Report, year: int) -> tuple[Form, ...]:
    """その年分の書類で使う帳票。消費税の申告書だけは、付表も含む。"""
    return tuple(f for f in load() if f.report == report and f.year_from <= year <= f.year_to)
