"""様式の定義と値から、欄ごとの表示と、値を入れた様式を作る。"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from filing.forms.definition import Cell, Form, Page, Rows
from filing.types.forms import FilledCell, FilledForm, FilledPage, FilledRows
from filing.types.reports import Line, RenderedPage


@dataclass(frozen=True)
class Rendered:
    pages: list[RenderedPage]
    # 値の無い、必須の欄の名前
    missing: list[str]


def look_up(values: Mapping[str, Any], path: str) -> Any:
    """点で区切った名前の値。名前が無ければ、定義の誤りなので KeyError にする。"""
    found: Any = values
    for name in path.split("."):
        found = found[name]
    return found


def cell_value(cell: Cell, values: Mapping[str, Any]) -> Any:
    """欄の値。値の無い欄と、合計でない 0 円の欄は None にする。"""
    if cell.lines:
        found: Any = sum(values["lines"].get(name, 0) for name in cell.lines)
    elif cell.opening:
        found = values["opening"].get(cell.opening, 0)
    elif cell.closing:
        found = values["closing"].get(cell.closing, 0)
    else:
        assert cell.value is not None
        found = look_up(values, cell.value)
    if found == "" or (found == 0 and cell.format in ("AMOUNT", "NUMBER") and not cell.total):
        return None
    return found


def render(form: Form, values: Mapping[str, Any]) -> Rendered:
    pages, missing = [], []
    for page in used_pages(form, values):
        lines: list[Line] = []
        for item in page.items:
            if isinstance(item, Rows):
                lines += _rows(item, values)
                continue
            found = cell_value(item, values)
            if found is None and item.required:
                missing.append(f"{page.title} {item.label}")
            lines.append(_line(item, item.label, found))
        pages.append(RenderedPage(title=page.title, lines=lines))
    return Rendered(pages, missing)


def fill(form: Form, values: Mapping[str, Any]) -> FilledForm:
    """値を入れた様式。"""
    return FilledForm(
        title=form.title,
        form=form.form,
        version=form.version,
        pages=tuple(
            FilledPage(page.title, tuple(_filled(item, values) for item in page.items))
            for page in used_pages(form, values)
        ),
    )


def _filled(item: Cell | Rows, values: Mapping[str, Any]) -> FilledCell | FilledRows:
    if isinstance(item, Cell):
        return _filled_cell(item, values)
    return FilledRows(
        label=item.label,
        tag=item.tag,
        labels={cell.tag: cell.label for cell in item.fields},
        rows=tuple(
            tuple(_filled_cell(cell, row) for cell in item.fields)
            for row in look_up(values, item.rows)
        ),
    )


def _filled_cell(cell: Cell, values: Mapping[str, Any]) -> FilledCell:
    return FilledCell(cell.label, cell.tag, cell.format, cell.value or "", cell_value(cell, values))


def used_pages(form: Form, values: Mapping[str, Any]) -> Iterator[Page]:
    """この年分で使うページ。"""
    return (page for page in form.pages if not page.when or look_up(values, page.when))


def _rows(item: Rows, values: Mapping[str, Any]) -> Iterator[Line]:
    """明細。様式 1 枚に入らない行も、続けて示す。"""
    for index, row in enumerate(look_up(values, item.rows)):
        sheet = f"（{index // item.max + 1} 枚目）" if index >= item.max else ""
        for cell in item.fields:
            name = f"{item.label} {index + 1}{sheet} {cell.label}"
            yield _line(cell, name, cell_value(cell, row))


def _line(cell: Cell, label: str, value: Any) -> Line:
    is_amount = cell.format == "AMOUNT"
    return Line(
        code=cell.code,
        label=label,
        text="" if value is None else _text(cell, value),
        copy_text="" if value is None else str(value) if is_amount else _text(cell, value),
        is_amount=is_amount,
        is_total=cell.total,
    )


def _text(cell: Cell, value: Any) -> str:
    match cell.format, value:
        case "AMOUNT", int():
            return f"△ {-value:,}" if value < 0 else f"{value:,}"
        case "DATE", date():
            return f"{value.year}年{value.month}月{value.day}日"
        case "YEAR", date():
            return f"{value.year}年"
        case "MONTH", date():
            return f"{value.year}年{value.month}月"
        case "DAY", date():
            return f"{value.month}月{value.day}日"
        case "RATE", Decimal():
            return f"{value.normalize():f}" if value % 1 else f"{value:.0f}"
        case (("TEXT" | "CODE" | "NUMBER" | "RATE"), (str() | int())):
            return str(value)
    raise TypeError(f"{cell.label} の値の型が、書式と合わない")
