"""Общие части страниц: отметка для проверки, таблицы с оценками, рисунок графа и просьба открыть файл."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from pandas.io.formats.style import Styler
from streamlit.elements.arrow import DataframeState

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH, LEVEL_HIGH, LOW, MEDIUM, level_of
from trace_lite.ledger import Transfer
from trace_lite.network import View, scheme_view
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Assessment
from ui import network_figures, state, style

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


def shortened(table: pd.DataFrame, hint: str = "Остальные можно найти поиском.") -> pd.DataFrame:
    """Верх очень длинной таблицы и пояснение, сколько строк не показано."""
    if len(table) > MAX_ROWS:
        style.note(f"Показаны первые {text.number(MAX_ROWS)} строк из {text.number(len(table))}. "
                   f"{hint}")
    return table.head(MAX_ROWS)


def numbers_table(key: str, columns: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    """Небольшая таблица: в первой колонке название, дальше числа."""
    with st.container(key=f"numbers_{key}"):
        st.table(pd.DataFrame(rows, columns=list(columns)).set_index(columns[0]))


def spaced(table: pd.DataFrame, *sums: str) -> Styler:
    """Суммы с пробелами между разрядами. Иначе браузер на другом языке покажет 752,000 вместо 752 000."""
    return table.style.format(text.amount, subset=list(sums))


def with_risk_colors(table: pd.DataFrame, column: str, *sums: str) -> Styler:
    """Окрашивает колонку с оценками: красный высокий риск, янтарный средний, серый низкий."""
    def color(score: int) -> str:
        level = level_of(score)
        return f"background-color: {style.TINT[level]}; color: {style.TEXT[level]}; font-weight: 600"
    return spaced(table, *sums).map(color, subset=[column])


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


# --- Граф ---------------------------------------------------------------------------------------


def legend(*, has_widths: bool = True) -> str:
    """Что означают цвет, форма узла и толщина стрелки."""
    risks = ((HIGH, "высокий риск"), (MEDIUM, "средний"), (LOW, "низкий"))
    shapes = [
        (15, 15, '<path d="M7.5 0 15 7.5 7.5 15 0 7.5Z"/>', "получил и отправил дальше"),
        (13, 13, '<path d="M0 0h13v13H0Z"/>', "собрал или получил в конце"),
    ]
    if has_widths:
        shapes.append((30, 10, '<path d="M0 3h19V0l11 5-11 5V7H0Z"/>', "чем толще стрелка, тем больше сумма"))
    items = [f'<i style="background:{style.FILL[level]}"></i>{name}' for level, name in risks]
    for width, height, path, name in shapes:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">'
               f'<g fill="{style.MUTED}">{path}</g></svg>')
        items.append(style.picture(svg, width, height) + name)
    return f'<div class="t-key">{"".join(f"<span>{item}</span>" for item in items)}</div>'


def draw(figure: go.Figure, view: View, *, is_big: bool = False, fits_phone: bool = False,
         can_open: bool = True) -> None:
    """Показывает граф. Нажатие на узел открывает этот счёт, а на телефоне счёт выбирают кнопкой под рисунком."""
    clicks = st.session_state.setdefault("clicks", 0)
    is_phone = state.is_phone()
    if is_phone:
        figure.update_layout(dragmode=False)  # палец листает страницу, а не двигает рисунок
    has_tools = is_big and not is_phone
    with st.container(key="swipe" if is_phone and not fits_phone else "graph"):
        event = st.plotly_chart(
            figure, theme=None, on_select="rerun" if can_open else "ignore", selection_mode="points",
            key=f"graph_{clicks}",
            config={"displayModeBar": has_tools, "scrollZoom": has_tools, "displaylogo": False,
                    "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d", "toImage"]})
    if is_phone and not fits_phone:
        style.note("Рисунок шире экрана: листайте его вбок.")
    style.html(legend(has_widths=not is_big))  # на карте всей сети стрелки одинаковые
    if not can_open:
        return
    if is_phone:
        chosen = None if is_big else st.pills("Открыть счёт", list(view.positions), key=f"open_{clicks}")
    else:
        style.note("Нажмите на узел, чтобы открыть этот счёт.")
        names = (point.get("customdata") for point in event.selection.points)
        chosen = next((name for name in names if isinstance(name, str)), None)
    if chosen:
        st.session_state["clicks"] += 1  # новый ключ сбрасывает выделение на рисунке
        state.show_account(chosen)
        st.rerun()


def draw_case(analysis: Analysis, scheme: Scheme, *, can_open: bool = True, is_narrow: bool = False) -> None:
    """Путь денег в одном деле. На телефоне цепочку рисуем сверху вниз, чтобы она поместилась на экран."""
    view, is_phone = scheme_view(analysis, scheme), state.is_phone()
    vertical = network_figures.turned(view, scheme) if is_phone else None
    draw(network_figures.scheme_figure(vertical or view, scheme, analysis, is_narrow=is_narrow or is_phone), view,
         fits_phone=vertical is not None, can_open=can_open)


def transfers_table(analysis: Analysis, transfers: Sequence[Transfer]) -> None:
    """Операции с оценкой и главной причиной."""
    table = shortened(pd.DataFrame({
        "Риск": [analysis.transfers[item.id].score for item in transfers],
        "Операция": [item.id for item in transfers], "Время": [item.time for item in transfers],
        "Отправитель": [item.sender for item in transfers], "Получатель": [item.receiver for item in transfers],
        "Сумма, ₸": [item.amount for item in transfers],
        "Главная причина": [analysis.transfers[item.id].reasons[0] for item in transfers],
    }))
    st.dataframe(
        with_risk_colors(table, "Риск", "Сумма, ₸"), hide_index=True,
        column_config={  # номера и суммы занимают немного места, остальное достаётся причине
            "Риск": st.column_config.NumberColumn(width=60), "Операция": st.column_config.TextColumn(width=90),
            "Время": st.column_config.DatetimeColumn(format="DD.MM HH:mm", width=105),
            "Отправитель": st.column_config.TextColumn(width=105),
            "Получатель": st.column_config.TextColumn(width=105),
            "Сумма, ₸": st.column_config.NumberColumn(width=95),
            "Главная причина": st.column_config.TextColumn(width=600),
        })
