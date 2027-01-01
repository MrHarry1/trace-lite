"""Отчёт аналитика в PDF: одна схема или один счёт, причины, граф и список операций."""

from __future__ import annotations

import io
from collections import Counter
from collections.abc import Sequence
from html import escape
from math import atan2, cos, sin

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    KeepInFrame,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from trace_lite import fonts, text
from trace_lite.advice import Advice, account_advice, advice_for, doubt
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.fonts import BOLD, REGULAR
from trace_lite.ledger import Transfer
from trace_lite.network import View, account_view, scheme_view
from trace_lite.opinion import CASE_DOUBT
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Assessment

MARGIN = 18 * mm
WIDTH = A4[0] - 2 * MARGIN
INK, MUTED, RULE = HexColor("#10242D"), HexColor("#566A73"), HexColor("#D3DEE2")
ACCENT, PANEL = HexColor("#00788C"), HexColor("#EFF4F6")
LEVELS = {HIGH: HexColor("#D6372F"), MEDIUM: HexColor("#F0A31C"), LOW: HexColor("#93A5AD")}

DISCLAIMER = (
    "Подсказка для аналитика, не автоматическое обвинение. Оценка показывает, что операцию стоит "
    "проверить, и не доказывает вину владельца счёта. Решение принимает человек.")
MAX_ROWS = 24
CAPTION = 7.5  # размер номера счёта на графе


def scheme_report(analysis: Analysis, scheme: Scheme) -> bytes:
    """Отчёт по схеме."""
    fonts.register()
    accounts = [
        [account, role, str(analysis.accounts[account].score)] for account, role in scheme.roles.items()
    ]
    return _build(scheme.name, [
        _paragraph(escape(scheme.story)),
        *([_paragraph(f"<b>Второе мнение.</b> {CASE_DOUBT}")] if analysis.opinion.doubts_case(scheme) else []),
        _picture(scheme_view(analysis, scheme), analysis),
        *_advice(advice_for(scheme), doubt(analysis, scheme)),
        *_transfers("Операции по порядку", analysis, scheme.transfers),
        *_section("Счета и их роли", _table(["Счёт", "Роль", "Оценка"], accounts[:MAX_ROWS], [120, 220, 60]),
                  _only_part(len(accounts), "счетов")),
    ])


def account_report(analysis: Analysis, account: str) -> bytes:
    """Отчёт по счёту."""
    fonts.register()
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
        *_transfers("Операции счёта", analysis, items),
    ])


# --- Страница ----------------------------------------------------------------------------------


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
    if not found.signals:
        return [_paragraph(escape(found.reasons[0]))]
    rows = [[points, _paragraph(escape(reason))] for points, reason, _ in found.explanation()]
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


def _section(title: str, table: Table, note: str = "") -> list[Flowable]:
    """Таблица с заголовком. Заголовок не остаётся внизу страницы один."""
    return [CondPageBreak(110), _heading(title), *([_paragraph(note)] if note else []), table]


def _only_part(count: int, what: str) -> str:
    """Честное предупреждение, если в таблицу вошло не всё."""
    return f"В таблице {MAX_ROWS} {what} из {count}." if count > MAX_ROWS else ""


def _transfers(title: str, analysis: Analysis, transfers: Sequence[Transfer]) -> list[Flowable]:
    """Операции по времени. Если их много, остаются самые рискованные."""
    kept = sorted(transfers, key=lambda item: -analysis.transfers[item.id].score)[:MAX_ROWS]
    rows = [
        [item.id, text.moment(item.time), item.sender, item.receiver, text.money(item.amount),
         str(analysis.transfers[item.id].score)]
        for item in sorted(kept, key=lambda item: (item.time, item.id))
    ]
    table = _table(["Операция", "Время", "Отправитель", "Получатель", "Сумма", "Оценка"], rows,
                   [66, 100, 88, 88, 90, 50])
    return _section(title, table, _only_part(len(transfers), "самые рискованные операции"))


def _table(header: list[str], rows: list[list[str]], widths: list[float]) -> Table:
    """Последний столбец с оценкой стоит справа, длинный номер переносится на новую строку."""
    style = ParagraphStyle("cell", fontName=REGULAR, fontSize=8.5, leading=10.5, textColor=INK)
    cells = [[*(Paragraph(escape(cell), style) for cell in row[:-1]), row[-1]] for row in rows]
    table = Table([header, *cells], colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), BOLD, 8.5), ("FONT", (0, 1), (-1, -1), REGULAR, 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK), ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE), ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("VALIGN", (0, 1), (-1, -1), "TOP"),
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
    names = {name: text.short_name(name) for name in view.positions}
    margin = 20 + max(fonts.width(name, CAPTION) for name in names.values())
    in_column = Counter(x)
    drawing = Drawing(WIDTH, height)
    drawing.add(Rect(0, 0, WIDTH, height, rx=4, fillColor=PANEL, strokeColor=None))

    def scaled(value: float, low: float, high: float, size: float, margin: float) -> float:
        return size / 2 if high == low else margin + (value - low) / (high - low) * (size - 2 * margin)

    place = {
        name: (scaled(px, min(x), max(x), WIDTH, margin), scaled(py, min(y), max(y), height, 30))
        for name, (px, py) in view.positions.items()
    }
    radius = 5 if is_dense else 8
    for sender, receiver in view.graph.edges:
        _draw_arrow(drawing, place[sender], place[receiver], radius + 2)
    for name, (cx, cy) in place.items():
        drawing.add(Circle(cx, cy, radius, fillColor=LEVELS[analysis.accounts[name].level],
                           strokeColor=white, strokeWidth=1.5))
        column = view.positions[name][0]
        side = (column == max(x)) - (column == min(x)) if in_column[column] > 1 else 0  # у крайних столбцов сбоку
        drawing.add(String(cx + side * (radius + 4), cy - 2.5 if side else cy - radius - 10, names[name],
                           fontName=REGULAR, fontSize=CAPTION, fillColor=INK,
                           textAnchor={-1: "end", 0: "middle", 1: "start"}[side]))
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
