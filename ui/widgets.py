"""Общие части страниц: отметка для проверки, таблица с оценками и просьба открыть файл."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape

import pandas as pd
import streamlit as st
from pandas.io.formats.style import Styler
from streamlit.elements.arrow import DataframeState

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.config import LEVEL_HIGH, MEDIUM, level_of
from trace_lite.scoring import Assessment
from ui import state, style

MAX_ROWS = 5_000  # больше строк браузеру тяжело, а поиск всё равно идёт по всему файлу


def ask_for_file() -> None:
    """Экран для страниц, которым нужен открытый файл."""
    st.title("Сначала откройте файл")
    style.lead("Загрузите CSV с операциями или откройте демо-файл на странице «Данные».")
    if st.button("Перейти к данным", type="primary"):
        st.switch_page("ui/pages/data.py")


def mark_button(item: str, kind: str, score: int, reason: str, *, is_wide: bool = False) -> None:
    """Кнопка «Отметить для проверки». Повторное нажатие снимает отметку."""
    is_marked = item in state.marks()
    st.button(
        "Снять отметку" if is_marked else "Отметить для проверки", key=f"mark_{item}",
        icon=":material/bookmark_added:" if is_marked else ":material/bookmark:",
        on_click=state.toggle_mark, args=(item, kind, score, reason),
        width="stretch" if is_wide else "content")


def shortened(table: pd.DataFrame) -> pd.DataFrame:
    """Верх очень длинной таблицы и пояснение, сколько строк не показано."""
    if len(table) > MAX_ROWS:
        style.note(f"Показаны первые {text.number(MAX_ROWS)} строк из {text.number(len(table))}. "
                   "Остальные можно найти поиском.")
    return table.head(MAX_ROWS)


def numbers_table(key: str, columns: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    """Небольшая таблица: в первой колонке название, дальше числа."""
    with st.container(key=f"numbers_{key}"):
        st.table(pd.DataFrame(rows, columns=list(columns)).set_index(columns[0]))


def with_risk_colors(table: pd.DataFrame, column: str) -> Styler:
    """Окрашивает колонку с оценками: красный высокий риск, янтарный средний, серый низкий."""
    def color(score: int) -> str:
        level = level_of(score)
        return f"background-color: {style.TINT[level]}; color: {style.TEXT[level]}; font-weight: 600"
    return table.style.map(color, subset=[column])


def clicked_row(event: DataframeState, table: pd.DataFrame) -> pd.Series:
    """Строка таблицы, на которую нажали. Пока не нажали или строку убрал фильтр, это первая строка."""
    cells = event.selection.cells
    return table.iloc[cells[0][0] if cells and cells[0][0] < len(table) else 0]


def why(found: Assessment) -> None:
    """Причины оценки, а у средней ещё и правило, которое не пускает её выше."""
    style.html(style.reasons(found))
    if found.is_limited and found.level == MEDIUM:
        style.note("Эти признаки только усиливают другие. Без признака поведения оценка не поднимается "
                   f"выше {LEVEL_HIGH - 1}.")


def account_summary(analysis: Analysis, name: str) -> None:
    """Оценка счёта, его роль и сколько денег через него прошло."""
    received = sum(item.amount for item in analysis.ledger.incoming.get(name, []))
    sent = sum(item.amount for item in analysis.ledger.outgoing.get(name, []))
    style.html(style.score(analysis.accounts[name]))
    style.html(f"<p><b>{escape(analysis.roles[name])}</b><br>Получил {text.money(received)}<br>"
               f"Отправил {text.money(sent)}</p>")
