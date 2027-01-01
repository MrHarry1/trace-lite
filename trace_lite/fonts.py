"""Шрифт отчёта и рисунков: с кириллицей и знаком тенге, лежит в самом проекте."""

from functools import cache
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

REGULAR, BOLD = "Golos", "Golos-SemiBold"
FOLDER = Path(__file__).resolve().parent.parent / "static" / "fonts"


@cache
def register() -> None:
    """Подключает шрифт к reportlab. Достаточно одного раза."""
    pdfmetrics.registerFont(TTFont(REGULAR, FOLDER / "GolosText-Regular.ttf"))
    pdfmetrics.registerFont(TTFont(BOLD, FOLDER / "GolosText-SemiBold.ttf"))
    pdfmetrics.registerFontFamily(REGULAR, normal=REGULAR, bold=BOLD, italic=REGULAR, boldItalic=BOLD)


def width(line: str, size: float, *, is_bold: bool = False) -> float:
    """Ширина строки в пикселях при размере шрифта size."""
    register()
    return pdfmetrics.stringWidth(line, BOLD if is_bold else REGULAR, size)
