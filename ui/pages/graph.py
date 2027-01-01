"""Страница «Граф»: путь денег в деле, соседи счёта и вся сеть."""

from collections.abc import Sequence
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from trace_lite import assistant, roles, text
from trace_lite.advice import ADVICE, VICTIM_NOTE, Advice, account_advice, doubt
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.ledger import Transfer
from trace_lite.network import Group, View, account_view, group_view, scheme_view
from trace_lite.report import account_report, scheme_report
from trace_lite.schemes.base import Scheme
from ui import network_figures, state, style
from ui.widgets import account_summary, ask_for_file, mark_button, shortened, why, with_risk_colors

WHOLE = "Вся сеть"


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


def draw(figure: go.Figure, view: View, *, is_big: bool = False, fits_phone: bool = False) -> None:
    """Показывает граф. Нажатие на узел открывает этот счёт, а на телефоне счёт выбирают кнопкой под рисунком."""
    clicks = st.session_state.setdefault("clicks", 0)
    is_phone = state.is_phone()
    if is_phone:
        figure.update_layout(dragmode=False)  # палец листает страницу, а не двигает рисунок
    has_tools = is_big and not is_phone
    with st.container(key="swipe" if is_phone and not fits_phone else "graph"):
        event = st.plotly_chart(
            figure, theme=None, on_select="rerun", selection_mode="points", key=f"graph_{clicks}",
            config={"displayModeBar": has_tools, "scrollZoom": has_tools, "displaylogo": False,
                    "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d", "toImage"]})
    if is_phone and not fits_phone:
        style.note("Рисунок шире экрана: листайте его вбок.")
    style.html(legend(has_widths=not is_big))  # на карте всей сети стрелки одинаковые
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


def advice(found: Advice | None) -> None:
    """Что проверить и чем это может объясняться."""
    if found:
        style.html(f"<p><b>Что проверить.</b> {escape(found.check)}</p>"
                   f"<p><b>Возможное честное объяснение.</b> {escape(found.innocent)}</p>")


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
        with_risk_colors(table, "Риск"), hide_index=True,
        column_config={
            "Время": st.column_config.DatetimeColumn(format="DD.MM HH:mm"),
            "Сумма, ₸": st.column_config.NumberColumn(format="localized"),
            "Главная причина": st.column_config.TextColumn(width="large"),
        })


def case_buttons(schemes: Sequence[Scheme], place: str) -> None:
    """Кнопки, которые открывают дела на графе."""
    for scheme in schemes:
        st.button(f"{scheme.name}, {text.day(scheme.started)}", key=f"{place}_{scheme.id}", width="stretch",
                  icon=":material/account_tree:", on_click=state.show_case, args=(scheme.id,))


# --- Дело ---------------------------------------------------------------------------------------


def case(analysis: Analysis) -> None:
    """Путь денег в одном деле."""
    schemes = {scheme.id: scheme for scheme in analysis.schemes}
    if not schemes:
        st.info("В этом файле схем не нашлось. Посмотрите отдельные счета или всю сеть.")
        return
    chosen = st.selectbox("Дело", list(schemes), format_func=lambda name: case_title(analysis, schemes[name]),
                          **state.keep("case", list(schemes)))
    scheme = schemes[chosen]
    found = analysis.riskiest(scheme)
    left, right = st.columns([5, 2], gap="large")
    with left:
        view = scheme_view(analysis, scheme)
        vertical = network_figures.turned(view, scheme) if state.is_phone() else None
        draw(network_figures.scheme_figure(vertical or view, scheme, analysis), view, fits_phone=vertical is not None)
        st.subheader("Операции по порядку")
        transfers_table(analysis, scheme.transfers)
    with right:
        style.html(style.score(found))
        style.html(f"<p>{escape(scheme.story)}</p>")
        if why_not_high := doubt(analysis, scheme):
            style.html(f"<p><b>Почему не высокий риск.</b> {escape(why_not_high)}</p>")
        advice(ADVICE[scheme.kind])
        mark_button(scheme.id, "дело", found.score, scheme.story, is_wide=True)
        st.download_button("Скачать отчёт PDF", scheme_report(analysis, scheme), f"trace-lite-{scheme.id}.pdf",
                           "application/pdf", icon=":material/download:", on_click="ignore", width="stretch")


def case_title(analysis: Analysis, scheme: Scheme) -> str:
    """Строка списка: оценка, название, сумма и дата."""
    return (f"{analysis.riskiest(scheme).score}  {scheme.name}, {text.money(scheme.amount)}, "
            f"{text.moment(scheme.started)}")


# --- Счёт ---------------------------------------------------------------------------------------


def account(analysis: Analysis) -> None:
    """Счёт, его соседи на 1–2 шага и объяснение оценки."""
    names = analysis.account_table["account"].tolist()
    choice, steps_place, shops_place = st.columns([4, 2, 2], vertical_alignment="bottom")
    name = choice.selectbox("Счёт", names, format_func=lambda item: account_title(analysis, item),
                            **state.keep("account", names))
    steps = steps_place.segmented_control(
        "Соседи", ["1 шаг", "2 шага"], **state.keep("steps", ["1 шаг", "2 шага"]))
    with_shops = shops_place.toggle("Показывать магазины", key="with_shops")
    view = account_view(analysis, name, 2 if steps == "2 шага" else 1, with_shops)
    left, right = st.columns([5, 2], gap="large")
    with left:
        draw(network_figures.account_figure(view, name, analysis), view)
        if view.hidden:
            style.note(f"Не поместилось: {text.plural(view.hidden, 'счёт', 'счёта', 'счетов')}. "
                       "Показаны соседи с самой высокой оценкой.")
        st.subheader("Почему такая оценка")
        why(analysis.accounts[name])
        explanation(analysis, name)
    with right:
        account_card(analysis, name)
    st.subheader("Операции счёта")
    items = [*analysis.ledger.outgoing.get(name, []), *analysis.ledger.incoming.get(name, [])]
    transfers_table(analysis, sorted(items, key=lambda item: -analysis.transfers[item.id].score))


def account_title(analysis: Analysis, name: str) -> str:
    """Строка списка: оценка, номер и роль."""
    return f"{analysis.accounts[name].score}  {name}, {analysis.roles[name].lower()}"


def account_card(analysis: Analysis, name: str) -> None:
    """Главное о счёте и действия с ним."""
    found, role = analysis.accounts[name], analysis.roles[name]
    account_summary(analysis, name)
    if role in roles.POSSIBLE_VICTIMS:
        st.info(VICTIM_NOTE)
    advice(account_advice(analysis, name))
    case_buttons(analysis.schemes_of(name)[:4], "account")
    mark_button(name, "счёт", found.score, found.reasons[0], is_wide=True)
    st.download_button("Скачать отчёт PDF", account_report(analysis, name), f"trace-lite-{name}.pdf",
                       "application/pdf", icon=":material/download:", on_click="ignore", width="stretch")


def explanation(analysis: Analysis, name: str) -> None:
    """Помощник: черновик объяснения простыми словами."""
    st.subheader("Объяснение словами")
    drafts = st.session_state.setdefault("drafts", {})
    with st.container(horizontal=True):
        is_asked = st.button("Объясни этот счёт", icon=":material/article:")
        with st.popover("Подключить нейросеть"):
            key = st.text_input("Ключ Anthropic API", type="password", key="api_key") or assistant.saved_key()
            style.note("Без ключа объяснение собирается по шаблону. С ключом его пишет модель Claude: в неё уходят "
                       "только посчитанные признаки, номера счетов заменены на условные. Ключ хранится до закрытия "
                       "страницы, запросы сервис хранит до 30 дней.")
    if is_asked:
        drafts[name] = assistant.explain(analysis, name), "Собрано по шаблону из признаков счёта, без нейросети"
        if key:
            try:
                with st.spinner("Модель пишет черновик"):
                    drafts[name] = assistant.ask_claude(analysis, name, key), f"Написала модель {assistant.MODEL}"
            except assistant.AssistantError as error:
                st.warning(f"{error} Ниже объяснение по шаблону.")
    if name in drafts:
        draft, source = drafts[name]
        paragraphs = "".join(f"<p>{escape(part)}</p>" for part in draft.split("\n") if part.strip())
        style.html(f'<div class="t-draft"><strong>{assistant.LABEL}. {source}</strong>{paragraphs}</div>')


# --- Вся сеть -----------------------------------------------------------------------------------


def network(file: state.Opened) -> None:
    """Все переводы файла и группы счетов, связанных риском."""
    analysis = file.analysis
    groups, view = file.network()
    titles = {WHOLE: f"{WHOLE}: {text.plural(len(view.positions), 'счёт', 'счёта', 'счетов')}"}
    titles |= {f"group-{group.number}": group_title(group) for group in groups}
    chosen = st.selectbox("Что показать", list(titles), format_func=titles.get, **state.keep("group", list(titles)))
    left, right = st.columns([5, 2], gap="large")
    group = next((group for group in groups if f"group-{group.number}" == chosen), None)
    with left:
        if group:
            inside = group_view(analysis, group)
            draw(network_figures.group_figure(inside, analysis), inside)
        else:
            draw(network_figures.network_figure(view, analysis), view, is_big=True)
            if view.hidden:
                style.note(f"Скрыто счетов: {text.number(view.hidden)}. Показаны счета с самой высокой оценкой.")
    with right:
        if group:
            style.html(f"<p><b>{text.plural(len(group.accounts), 'счёт', 'счёта', 'счетов')}</b> связаны рискованными "
                       f"переводами на {text.money(group.amount)}. Эти дела стоит проверять вместе.</p>")
            case_buttons(group.schemes, "group")
        else:
            style.html(
                f"<p>Красные стрелки: операции с оценкой 70 и выше. Они распадаются на "
                f"<b>{text.plural(len(groups), 'группу', 'группы', 'групп')}</b>.</p>"
                "<p>Группа объединяет счета, которые связаны рискованными переводами теснее, чем с остальными. "
                "Внутри одной группы бывает несколько дел: например, один и тот же счёт участвует в круге "
                "и в ночной серии.</p><p>Выберите группу в списке сверху или нажмите на узел, чтобы открыть счёт.</p>")


def group_title(group: Group) -> str:
    """Строка списка: номер группы, счета и число дел."""
    return (f"Группа {group.number}: {text.plural(len(group.accounts), 'счёт', 'счёта', 'счетов')}, "
            f"{text.plural(len(group.schemes), 'дело', 'дела', 'дел')}, {text.money_short(group.amount)}")


current = state.opened()
if current is None:
    ask_for_file()
else:
    st.title("Путь денег")
    style.lead(f"{style.DISCLAIMER}.")
    modes = {
        "Дело": lambda: case(current.analysis),
        "Счёт": lambda: account(current.analysis),
        WHOLE: lambda: network(current),
    }
    mode = st.segmented_control("Режим", list(modes), label_visibility="collapsed",
                                **state.keep("graph_mode", list(modes)))
    modes[mode or "Дело"]()
