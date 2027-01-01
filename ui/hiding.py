"""Первая часть страницы «Испытание»: человек прячет в файл выдуманную схему, а система её ищет."""

from html import escape
from time import perf_counter

import pandas as pd
import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from trace_lite import text
from trace_lite.advice import doubt
from trace_lite.codes import NAMES
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.honest import Story, honest_stories
from trace_lite.knobs import Knob, Values
from trace_lite.loading import COLUMNS
from trace_lite.trial import Outcome, Plot, Series, plots, repeat, run
from ui import state, style
from ui.widgets import draw_case, transfers_table, with_risk_colors

TRIES = 20
# Большую проверку запускает python -m research.hidden. Она идёт несколько минут, поэтому на странице только итог
BIG_TRIAL = "Так же мы спрятали 1000 случайных схем в наших границах. Целиком нашлись **994 из 1000**."
WHOLE, PART, MISSED = "целиком", "часть", "не видно"


@st.cache_resource(max_entries=4, show_spinner=False)
def hide(kind: str, values: Values, seed: int, rules: int) -> tuple[Outcome, float]:
    """Прячет схему в демо-файл, проверяет весь файл заново и засекает, сколько секунд это заняло."""
    analysis = state.demo().analysis
    started = perf_counter()
    return run(analysis, plots(analysis)[kind], values, seed), perf_counter() - started


@st.cache_data(max_entries=20_000, show_spinner=False)
def glance(kind: str, values: Values, seed: int, rules: int) -> tuple[str, str]:
    """Коротко: нашлась ли схема и какая у дела оценка. Сам анализ не храним, их на странице десятки."""
    analysis = state.demo().analysis
    outcome = run(analysis, plots(analysis)[kind], values, seed)
    if not outcome.found:
        return MISSED, LOW
    return WHOLE if outcome.is_whole else PART, outcome.found.level


@st.cache_data(max_entries=20, show_spinner=False)
def honest(seed: int, rules: int) -> list[Story]:
    """Честные истории, которые спрятали в тот же файл."""
    return honest_stories(state.demo().analysis, seed)


@st.cache_data(max_entries=100, show_spinner=f"Прячу схему {TRIES} раз на разных счетах")
def series(kind: str, values: Values, rules: int) -> Series:
    """Та же схема на других счетах и в другие дни."""
    analysis = state.demo().analysis
    return repeat(analysis, plots(analysis)[kind], values, TRIES)


# --- Параметры ----------------------------------------------------------------------------------


def controls(plot: Plot) -> tuple[dict[str, int], dict[str, DeltaGenerator]]:
    """Ползунки и место под каждым из них для точек."""
    values, places = {}, {}
    for key, knob in plot.knobs.items():
        border = f"система ищет {knob.border}" if knob.border else "подходит любое"
        with st.container(gap=None):
            values[key] = st.select_slider(f"{knob.name} :gray[{border}]", knob.values, format_func=knob.show,
                                           **state.keep_value(f"trial_{plot.kind}_{key}", knob.start))
            places[key] = st.empty()
    return values, places


def dots(knob: Knob, looks: list[tuple[str, str]]) -> str:
    """Точки под ползунком: что будет при каждом его положении, если остальное не трогать."""
    return '<div class="t-dots">' + "".join(
        f'<i class="{CLASSES[look]}" style="color:{style.FILL[level]}" title="{knob.show(value)}: {look}"></i>'
        for value, (look, level) in zip(knob.values, looks, strict=True)) + "</div>"


CLASSES = {WHOLE: "whole", PART: "part", MISSED: "missed"}
KEY = ((WHOLE, HIGH, "нашли целиком, высокий риск"), (WHOLE, MEDIUM, "целиком, средний"), (PART, HIGH, "часть"),
       (MISSED, LOW, "схему не видно"))


def key() -> None:
    """Что означают точки."""
    items = "".join(f'<span><i class="{CLASSES[look]}" style="color:{style.FILL[level]}"></i>{words}</span>'
                    for look, level, words in KEY)
    style.html(f'<div class="t-key t-dot-key">{items}</div>')
    style.note("Точка под ползунком показывает, что будет, если поставить его туда, а остальное не трогать.")


# --- Ответ системы ------------------------------------------------------------------------------


def answer(plot: Plot, values: Values, outcome: Outcome) -> None:
    """Нашлась ли схема, что в неё попало и почему."""
    count = f"{text.plural(outcome.caught, 'операция', 'операции', 'операций')} из {len(outcome.hidden)}"
    if outcome.found:
        style.html(style.score(outcome.found))
        head = "Схема найдена целиком" if outcome.is_whole else "Найдена часть схемы"
        style.html(f'<p class="t-lead"><b>{head}: {count}.</b> {escape(outcome.case.story)}</p>')
    else:
        style.html('<p class="t-lead"><b>Схему система не видит.</b></p>')
    style.html('<div class="t-text">' + "".join(
        f"<p>{escape(line)}</p>" for line in remarks(plot, values, outcome)) + "</div>")


def remarks(plot: Plot, values: Values, outcome: Outcome) -> list[str]:
    """Пояснения к ответу: какая граница пройдена, что видно и без схемы, попало ли в дело лишнее."""
    crossed = {name: plot.knobs[name] for name in plot.crossed(values)}
    lines = [f"{knob.name}: {knob.show(values[name])}, а система ищет {knob.border}." for name, knob in crossed.items()]
    if lines and outcome.is_whole:
        lines.append("Граница уже пройдена, но схему всё ещё видно.")
    if not lines and not outcome.is_whole:
        lines.append("Все параметры в границах, но чужой перевод случайно оказался ближе по сумме, чем настоящий. "
                     "Так система и ошибается.")
    if not outcome.found:
        best = max(outcome.analysis.transfers[item.id].score for item in outcome.hidden)
        if outcome.flagged:
            lines.append(f"Но {text.plural(outcome.flagged, 'операция', 'операции', 'операций')} из "
                         f"{len(outcome.hidden)} всё равно в списке на проверку: сумма намного больше обычной "
                         "для этих счетов.")
        else:
            alone = (f"операции получили не больше {text.plural(best, 'балла', 'баллов', 'баллов')}" if best else
                     "в операциях нет ничего необычного")
            lines.append(f"По отдельности {alone}, и в список на проверку они не попадут.")
    elif why_not_high := doubt(outcome.analysis, outcome.case):
        lines.append(f"Почему не высокий риск: {why_not_high[0].lower()}{why_not_high[1:]} "
                     "Дело попадёт в раздел «Уточнить».")
    if outcome.strangers and outcome.found:
        lines.append(f"Посторонних переводов рядом: {len(outcome.strangers)}, "
                     f"высокий риск по ошибке получили: {outcome.false_alarms}.")
    return lines


def again(plot: Plot, values: Values) -> None:
    """Повторяет испытание на других счетах: вдруг с первого раза просто повезло."""
    total = series(plot.kind, values, state.rules_version())
    strangers = (f" Посторонних переводов рядом было {total.strangers}, "
                 f"высокий риск по ошибке получили {total.false_alarms}."
                 if total.strangers else "")
    st.info(f"Спрятали ещё {total.tries} раз на случайных счетах и в разные дни. "
            f"Целиком нашли {total.whole} из {total.tries}.{strangers}\n\n{BIG_TRIAL}")


def open_on_graph(outcome: Outcome) -> None:
    """Открывает файл вместе со спрятанной схемой: дальше с ним можно работать на всех страницах."""
    state.open_trial(outcome.analysis.transactions[list(COLUMNS)].to_csv(index=False).encode())
    state.show_case(outcome.case.id)
    st.switch_page("ui/pages/graph.py")


def honest_people(stories: list[Story]) -> None:
    """Не обвинит ли система обычных людей."""
    st.subheader("А честных людей система не тронет?")
    alarms = sum(story.found.level == HIGH for story in stories)
    style.lead(f"Мы спрятали в тот же файл ещё {len(stories)} честных историй. В список на проверку попали {alarms}: "
               "по самим операциям их от обмана не отличить. Поэтому система не обвиняет, а решение принимает человек.")
    table = pd.DataFrame({
        "Риск": [story.found.score for story in stories], "История": [story.name for story in stories],
        "Что произошло": [story.about for story in stories],
        "Что говорит система": [story.found.reasons[0] for story in stories],
    })
    st.dataframe(with_risk_colors(table, "Риск"), hide_index=True, column_config={
        "Риск": st.column_config.NumberColumn(width=60), "История": st.column_config.TextColumn(width=130),
        "Что произошло": st.column_config.TextColumn(width=370),
        "Что говорит система": st.column_config.TextColumn(width=600),
    })


def show() -> None:
    """Ползунки схемы, ответ системы и честные истории для сравнения."""
    style.lead("Выберите схему. Мы запишем её операции в демо-файл организаторов под случайными счетами и проверим "
               "весь файл заново. Подсказок система не получает.")
    book = plots(state.demo().analysis)
    chosen = st.segmented_control("Схема", list(book), format_func=NAMES.get, label_visibility="collapsed",
                                  **state.keep("trial_kind", list(book)))
    plot = book[chosen or next(iter(book))]
    seed = st.session_state.setdefault("trial_seed", 1)
    left, right = st.columns([2, 3], gap="large")
    with left:
        style.html(f"<p>{escape(plot.about)}</p>")
        with st.container(key="knobs"):
            values, places = controls(plot)
        key()
    outcome, seconds = hide(plot.kind, values, seed, state.rules_version())
    with right:
        answer(plot, values, outcome)
        draw_case(outcome.analysis, outcome.picture, can_open=False)
        with st.container(horizontal=True):
            if st.button("Спрятать на других счетах", icon=":material/shuffle:"):
                st.session_state["trial_seed"] += 1
                st.rerun()
            is_repeated = st.button(f"Повторить {TRIES} раз", icon=":material/repeat:")
            if outcome.case and st.button("Открыть на графе", icon=":material/account_tree:"):
                open_on_graph(outcome)
        if is_repeated:
            again(plot, values)
    st.subheader("Что мы спрятали")
    transfers_table(outcome.analysis, outcome.hidden)
    style.note(f"Номера на букву X нужны только нам с вами: на оценку номер операции не влияет. Весь файл, "
               f"{text.plural(len(outcome.analysis.transfers), 'операция', 'операции', 'операций')}, "
               f"проверен заново за {1000 * seconds:.0f} мс.")
    honest_people(honest(seed, state.rules_version()))
    for name, knob in plot.knobs.items():  # в самом конце: ответ уже на экране, а точки считаются пару секунд
        places[name].html(dots(knob, [glance(plot.kind, {**values, name: value}, seed, state.rules_version())
                                      for value in knob.values]))
