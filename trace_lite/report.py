"""Отчёт аналитика в PDF: одна схема или один счёт, причины, граф и список операций."""

from __future__ import annotations

import io
from collections.abc import Sequence
from functools import cache
from html import escape
from math import atan2, cos, sin
from pathlib import Path

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    KeepInFrame,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from trace_lite import text
from trace_lite.advice import ADVICE, Advice, account_advice, doubt
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.ledger import Transfer
from trace_lite.network import View, account_view, scheme_view
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Assessment

FONTS = Path(__file__).resolve().parent.parent / "static" / "fonts"
REGULAR, BOLD = "Golos", "Golos-SemiBold"
MARGIN = 18 * mm
WIDTH = A4[0] - 2 * MARGIN
INK, MUTED, RULE = HexColor("#10242D"), HexColor("#566A73"), HexColor("#D3DEE2")
ACCENT, PANEL = HexColor("#00788C"), HexColor("#EFF4F6")
LEVELS = {HIGH: HexColor("#D6372F"), MEDIUM: HexColor("#F0A31C"), LOW: HexColor("#93A5AD")}

DISCLAIMER = (
    "Подсказка для аналитика, не автоматическое обвинение. Оценка показывает, что операцию стоит "
    "проверить, и не доказывает вину владельца счёта. Решение принимает человек.")
MAX_ROWS = 24


def scheme_report(analysis: Analysis, scheme: Scheme) -> bytes:
    """Отчёт по схеме."""
    _register_fonts()
    accounts = [
        [account, role, str(analysis.accounts[account].score)] for account, role in scheme.roles.items()
    ]
    return _build(scheme.name, [
        _paragraph(scheme.story),
        _picture(scheme_view(analysis, scheme), analysis),
        *_advice(ADVICE[scheme.kind], doubt(analysis, scheme)),
        _heading("Операции по порядку"),
        _transfers(analysis, scheme.transfers),
        _heading("Счета и их роли"),
        _table(["Счёт", "Роль", "Оценка"], accounts[:MAX_ROWS], [90, 220, 60]),
    ])


def account_report(analysis: Analysis, account: str) -> bytes:
    """Отчёт по счёту."""
    _register_fonts()
    found, schemes = analysis.accounts[account], analysis.schemes_of(account)
    items = sorted(
        [*analysis.ledger.outgoing.get(account, []), *analysis.ledger.incoming.get(account, [])],
        key=lambda item: item.time)
    return _build(f"Счёт {account}", [
        _paragraph(f"<b>{found.score} из 100, {found.level.lower()} риск.</b> "
                   f"Роль: {analysis.roles[account].lower()}."),
        *_reasons(found),
        _picture(account_view(analysis, account), analysis),
        *(_paragraph(f"<b>{escape(scheme.name)}.</b> {escape(scheme.story)}") for scheme in schemes[:3]),
        *_advice(account_advice(analysis, account)),
        _heading("Операции счёта"),
        _transfers(analysis, items),
    ])


# --- Страница ----------------------------------------------------------------------------------


@cache
def _register_fonts() -> None:
    """Подключает шрифт с кириллицей и знаком тенге. Достаточно одного раза."""
    pdfmetrics.registerFont(TTFont(REGULAR, FONTS / "GolosText-Regular.ttf"))
    pdfmetrics.registerFont(TTFont(BOLD, FONTS / "GolosText-SemiBold.ttf"))
    pdfmetrics.registerFontFamily(REGULAR, normal=REGULAR, bold=BOLD, italic=REGULAR, boldItalic=BOLD)


def _build(title: str, content: Sequence[Flowable]) -> bytes:
    buffer = io.BytesIO()
    frame_padding = 6  # столько reportlab добавляет к полям сам
    document = SimpleDocTemplate(
        buffer, pagesize=A4, title=f"TRACE Lite. {title}", author="TRACE Lite",
        leftMargin=MARGIN - frame_padding, rightMargin=MARGIN - frame_padding, topMargin=14 * mm, bottomMargin=20 * mm)
    document.build(
        [Paragraph(escape(title), ParagraphStyle("title", fontName=BOLD, fontSize=20, leading=26, textColor=INK)),
         Spacer(1, 6), *content],
        onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()


def _footer(canvas, _document) -> None:
    canvas.saveState()
    note = Paragraph(DISCLAIMER, ParagraphStyle("note", fontName=REGULAR, fontSize=8, leading=10.5, textColor=MUTED))
    _, height = note.wrap(WIDTH, 40)
    note.drawOn(canvas, MARGIN, 9 * mm + 14 - height / 2)
    canvas.restoreState()


def _heading(content: str) -> Paragraph:
    return Paragraph(content, ParagraphStyle(
        "heading", fontName=BOLD, fontSize=12.5, leading=17, textColor=INK, spaceBefore=12, spaceAfter=5))


def _paragraph(content: str) -> Paragraph:
    return Paragraph(content, ParagraphStyle(
        "body", fontName=REGULAR, fontSize=10, leading=14.5, textColor=INK, spaceAfter=5))


def _reasons(found: Assessment) -> list[Flowable]:
    rows = [[f"+{points}", _paragraph(escape(signal.text))] for signal, points in found.contributions()]
    if not rows:
        return [_paragraph(escape(found.reasons[0]))]
    table = Table(rows, colWidths=[34, WIDTH - 34])
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (0, -1), BOLD, 10), ("TEXTCOLOR", (0, 0), (0, -1), INK),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    return [table]


def _advice(advice: Advice | None, why_not_high: str = "") -> list[Flowable]:
    if advice is None:
        return []
    return [
        *([_paragraph(f"<b>Почему не высокий риск.</b> {why_not_high}")] if why_not_high else []),
        _heading("Что проверить"), _paragraph(advice.check),
        _paragraph(f"<b>Возможное честное объяснение.</b> {advice.innocent}"),
    ]


def _transfers(analysis: Analysis, transfers: Sequence[Transfer]) -> Flowable:
    """Операции по времени. Если их много, остаются самые рискованные."""
    kept = sorted(transfers, key=lambda item: -analysis.transfers[item.id].score)[:MAX_ROWS]
    rows = [
        [item.id, text.moment(item.time), item.sender, item.receiver, text.money(item.amount),
         str(analysis.transfers[item.id].score)]
        for item in sorted(kept, key=lambda item: (item.time, item.id))
    ]
    return _table(["Операция", "Время", "Отправитель", "Получатель", "Сумма", "Оценка"], rows,
                  [66, 100, 88, 88, 90, 50])


def _table(header: list[str], rows: list[list[str]], widths: list[float]) -> Table:
    table = Table([header, *rows], colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), BOLD, 8.5), ("FONT", (0, 1), (-1, -1), REGULAR, 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK), ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE), ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    return table


# --- Граф ---------------------------------------------------------------------------------------


def _picture(view: View, analysis: Analysis) -> Flowable:
    """Тот же граф, что в интерфейсе: стрелки показывают направление денег."""
    x = [place for place, _ in view.positions.values()]
    y = [place for _, place in view.positions.values()]
    rows = max(y) - min(y) + 1
    height = min(230.0, 60 + 34 * rows)
    is_dense = height / rows < 26
    drawing = Drawing(WIDTH, height)
    drawing.add(Rect(0, 0, WIDTH, height, rx=4, fillColor=PANEL, strokeColor=None))

    def scaled(value: float, low: float, high: float, size: float, margin: float) -> float:
        return size / 2 if high == low else margin + (value - low) / (high - low) * (size - 2 * margin)

    place = {
        name: (scaled(px, min(x), max(x), WIDTH, 52), scaled(py, min(y), max(y), height, 30))
        for name, (px, py) in view.positions.items()
    }
    radius = 5 if is_dense else 8
    for sender, receiver in view.graph.edges:
        _draw_arrow(drawing, place[sender], place[receiver], radius + 2)
    for name, (cx, cy) in place.items():
        drawing.add(Circle(cx, cy, radius, fillColor=LEVELS[analysis.accounts[name].level],
                           strokeColor=white, strokeWidth=1.5))
        is_left = is_dense and view.positions[name][0] == min(x)
        drawing.add(String(cx - radius - 4 if is_left else cx, cy - 3 if is_left else cy - radius - 10, name,
                           fontName=REGULAR, fontSize=7.5, fillColor=INK, textAnchor="end" if is_left else "middle"))
    return KeepInFrame(WIDTH, height + 8, [drawing, Spacer(1, 8)])


def _draw_arrow(drawing: Drawing, start: tuple[float, float], end: tuple[float, float], gap: float) -> None:
    angle = atan2(end[1] - start[1], end[0] - start[0])
    tip = end[0] - gap * cos(angle), end[1] - gap * sin(angle)
    drawing.add(Line(*start, *tip, strokeColor=ACCENT, strokeWidth=1.3))
    wings = [
        coordinate for turn in (2.7, -2.7)
        for coordinate in (tip[0] + 7 * cos(angle + turn), tip[1] + 7 * sin(angle + turn))
    ]
    drawing.add(Polygon([*tip, *wings], fillColor=ACCENT, strokeColor=ACCENT, strokeWidth=0.5))
