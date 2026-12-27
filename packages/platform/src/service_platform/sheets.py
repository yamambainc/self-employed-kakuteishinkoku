"""同じ内容の表を、PDF と CSV に書き出す。"""

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    LongTable,
    PageTemplate,
    Paragraph,
    Spacer,
    TableStyle,
)

from service_platform.clock import JST

FONT = "BIZUDGothic"
FONT_FILE = Path(__file__).parent / "fonts" / "BIZUDGothic-Regular.ttf"
MARGIN = 12 * mm
# 表計算で、数式として読まれる文字
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")

Cell = str | int | None


@dataclass(frozen=True)
class Column:
    title: str
    # 1 行の中の幅の割合
    width: int
    is_amount: bool = False


@dataclass(frozen=True)
class Section:
    """見出しの付いた 1 つの表。heading が空なら、見出しを付けない。"""

    heading: str
    rows: Sequence[Sequence[Cell]]


@dataclass(frozen=True)
class Sheet:
    title: str
    columns: Sequence[Column]
    sections: Sequence[Section]
    # CSV で、見出しを入れる列の名前
    heading_title: str = ""
    # 各ページの余白に入れる語
    mark: str = ""
    # 各ページの下の余白に入れる注意
    footer: str = ""
    is_portrait: bool = False
    printed_at: datetime = field(default_factory=lambda: datetime.now(JST))


def to_csv(sheet: Sheet) -> bytes:
    """表計算ソフトが文字コードを見分けられるように、BOM を付ける。"""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    heading = [sheet.heading_title] if sheet.heading_title else []
    writer.writerow([*heading, *(c.title for c in sheet.columns)])
    for section in sheet.sections:
        name = [_plain(section.heading)] if heading else []
        for row in section.rows:
            writer.writerow([*name, *(_plain(cell) for cell in row)])
    return out.getvalue().encode("utf-8-sig")


def _plain(cell: Cell) -> str | int:
    if cell is None:
        return ""
    if isinstance(cell, str) and cell.startswith(FORMULA_STARTS):
        return f"'{cell}"
    return cell


def to_pdf(sheet: Sheet) -> bytes:
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, FONT_FILE))
    out = io.BytesIO()
    width, height = A4 if sheet.is_portrait else landscape(A4)
    document = BaseDocTemplate(
        out,
        pagesize=(width, height),
        title=sheet.title,
        author="",
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN + 8 * mm,
        bottomMargin=MARGIN + 4 * mm,
    )
    frame = Frame(
        document.leftMargin,
        document.bottomMargin,
        document.width,
        document.height,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
    )

    def decorate(canvas: Canvas, template: BaseDocTemplate) -> None:
        canvas.saveState()
        canvas.setFont(FONT, 11)
        canvas.drawString(MARGIN, height - MARGIN, sheet.title)
        canvas.setFont(FONT, 8)
        if sheet.mark:
            canvas.drawCentredString(width / 2, height - MARGIN, sheet.mark)
            canvas.drawCentredString(width / 2, MARGIN, sheet.mark)
        canvas.drawString(MARGIN, MARGIN, sheet.footer)
        printed = sheet.printed_at.astimezone(JST).strftime("%Y-%m-%d %H:%M")
        canvas.drawRightString(width - MARGIN, height - MARGIN, f"出力 {printed}")
        canvas.drawRightString(width - MARGIN, MARGIN, f"{template.page} ページ")
        canvas.restoreState()

    document.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=decorate)])
    document.build(_story(sheet, document.width))
    return out.getvalue()


def _amount(value: int) -> str:
    return f"△ {-value:,}" if value < 0 else f"{value:,}"


def _story(sheet: Sheet, width: float) -> list[Flowable]:
    text = ParagraphStyle("text", fontName=FONT, fontSize=7.5, leading=9.5, wordWrap="CJK")
    amount = ParagraphStyle("amount", parent=text, alignment=TA_RIGHT)
    heading = ParagraphStyle("heading", parent=text, fontSize=10, leading=14, keepWithNext=1)
    total = sum(c.width for c in sheet.columns)
    widths = [width * c.width / total for c in sheet.columns]
    style = TableStyle(
        [
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
    )

    def draw(cell: Cell, column: Column) -> Paragraph:
        shown = _amount(cell) if isinstance(cell, int) and column.is_amount else str(cell or "")
        return Paragraph(escape(shown), amount if column.is_amount else text)

    story: list[Flowable] = []
    for section in sheet.sections:
        if section.heading:
            story.append(Paragraph(escape(section.heading), heading))
        rows = [
            [draw(c.title, c) for c in sheet.columns],
            *(
                [draw(cell, column) for cell, column in zip(row, sheet.columns, strict=True)]
                for row in section.rows
            ),
        ]
        story += [
            LongTable(rows, colWidths=widths, repeatRows=1, style=style),
            Spacer(0, 6 * mm),
        ]
    return story or [Paragraph("記録はありません。", text)]
