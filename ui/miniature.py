"""Миниатюра схемы для карточки дела: по силуэту видно, цепочка это, круг или сбор."""

from __future__ import annotations

from trace_lite.analysis import Analysis
from trace_lite.network import scheme_view
from trace_lite.schemes.base import Scheme
from ui.style import ACCENT, FILL, PAPER, picture

WIDTH, HEIGHT, MARGIN = 120, 60, 9


def miniature(analysis: Analysis, scheme: Scheme) -> str:
    """Картинка с теми же счетами и переводами, что и на большом графе."""
    view = scheme_view(analysis, scheme)
    x = [place for place, _ in view.positions.values()]
    y = [place for _, place in view.positions.values()]
    place = {
        name: (_scaled(px, min(x), max(x), WIDTH), HEIGHT - _scaled(py, min(y), max(y), HEIGHT))
        for name, (px, py) in view.positions.items()
    }
    lines = "".join(
        f'<line x1="{place[a][0]:.1f}" y1="{place[a][1]:.1f}" x2="{place[b][0]:.1f}" y2="{place[b][1]:.1f}"/>'
        for a, b in view.graph.edges
    )
    radius = 5.5 if len(place) <= 7 else 3
    dots = "".join(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius}" fill="{FILL[analysis.accounts[name].level]}"/>'
        for name, (cx, cy) in place.items()
    )
    drawing = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}">'
               f'<g stroke="{ACCENT}" stroke-width="2">{lines}</g>'
               f'<g stroke="{PAPER}" stroke-width="1.5">{dots}</g></svg>')
    return picture(drawing, WIDTH, HEIGHT, "t-mini")


def _scaled(value: float, low: float, high: float, size: int) -> float:
    """Переводит координату графа в пиксели. Одинокий ряд встаёт по центру."""
    if high == low:
        return size / 2
    return MARGIN + (value - low) / (high - low) * (size - 2 * MARGIN)
