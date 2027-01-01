"""Вторая часть страницы «Испытание»: сдвинуть пороги и увидеть, как изменится список на проверку и почему."""

from collections import Counter
from functools import partial

import pandas as pd
import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.codes import NAMES
from trace_lite.config import HIGH
from trace_lite.knobs import Knob, Values
from trace_lite.quality import Quality, measure, trace_lite_alarms
from trace_lite.shift import KNOBS, USUAL, Shift, settings, shift
from ui import state, style
from ui.widgets import numbers_table, with_risk_colors

SMALL_FILE = 3_000  # числа под ползунками требуют полсотни проверок файла, большой пришлось бы долго ждать


@st.cache_resource(max_entries=4, show_spinner=False)
def shifted(content: bytes, values: Values, rules: int) -> Shift:
    """Тот же файл со сдвинутыми порогами."""
    file = state.opened_or_demo()
    return shift(file.analysis, file.loaded.transactions, values)


@st.cache_data(max_entries=1_000, show_spinner=False)
def glance(content: bytes, name: str, value: int, rules: int) -> tuple[int, int, bool]:
    """Сколько операций и дел будет, если сдвинуть один порог, и изменится ли от этого список."""
    file = state.opened_or_demo()
    found = shift(file.analysis, file.loaded.transactions, {name: value})
    return alarms(found.shifted), len(cases(found.shifted)), is_same(found)


@st.cache_resource(max_entries=8, show_spinner="Проверяю эти пороги на 20 выдуманных месяцах")
def quality(values: Values, rules: int) -> Quality:
    """Точность и полнота со сдвинутыми порогами."""
    return measure(detector=partial(trace_lite_alarms, config=settings(values)))


def alarms(analysis: Analysis) -> int:
    """Сколько операций попало в список на проверку."""
    return sum(found.level == HIGH for found in analysis.transfers.values())


def cases(analysis: Analysis) -> Counter[str]:
    """Сколько дел каждого вида в очереди на проверку."""
    return Counter(scheme.kind for scheme in analysis.schemes if analysis.riskiest(scheme).level == HIGH)


def is_same(found: Shift) -> bool:
    """Остались ли список операций и очередь дел прежними."""
    return not found.added and not found.gone and cases(found.usual) == cases(found.shifted)


# --- Ползунки -----------------------------------------------------------------------------------


def controls() -> tuple[dict[str, int], dict[str, DeltaGenerator]]:
    """Ползунки порогов и место под каждым из них для чисел."""
    values, places = {}, {}
    for name, knob in KNOBS.items():
        with st.container(gap=None):
            values[name] = st.select_slider(f"{knob.name} :gray[наш порог {knob.show(knob.start)}]", knob.values,
                                            format_func=knob.show, **state.keep_value(f"shift_{name}", knob.start))
            places[name] = st.empty()
    return values, places


def reset() -> None:
    """Возвращает все пороги на место."""
    st.session_state.update({f"shift_{name}": value for name, value in USUAL.items()})


def has_numbers(file: state.Opened) -> bool:
    """Есть ли под ползунками числа. В большом файле считать их долго, поэтому там их нет."""
    return len(file.analysis.transfers) <= SMALL_FILE


def numbers(file: state.Opened, places: dict[str, DeltaGenerator]) -> None:
    """Считает числа под всеми ползунками."""
    if has_numbers(file):
        for name, knob in KNOBS.items():
            places[name].html(counts(knob, [glance(file.content, name, value, state.rules_version())
                                            for value in knob.values]))
    st.session_state["shift_counted"] = state.fingerprint(file)


def counts(knob: Knob, looks: list[tuple[int, int, bool]]) -> str:
    """Числа под ползунком: сколько операций будет в списке при каждом положении."""
    return '<div class="t-dots">' + "".join(
        f'<i class="{"count" if same else "count other"}" title="{knob.show(value)}: '
        f"{text.plural(operations, 'операция', 'операции', 'операций')}, {text.plural(found, 'дело', 'дела', 'дел')}"
        f'">{operations}</i>'
        for value, (operations, found, same) in zip(knob.values, looks, strict=True)) + "</div>"


# --- Что изменилось -----------------------------------------------------------------------------


def headline(found: Shift, is_moved: bool) -> None:
    """Главный вывод: изменился ли список на проверку."""
    now, before = alarms(found.shifted), alarms(found.usual)
    cases_now, cases_before = cases(found.shifted).total(), cases(found.usual).total()
    listed = (f"{text.plural(now, 'операция', 'операции', 'операций')} и "
              f"{text.plural(cases_now, 'дело', 'дела', 'дел')}")
    if not is_moved:
        st.subheader(f"Сейчас в списке {listed}")
        style.html("<p>Сдвиньте любой порог, и файл проверится заново.</p>")
    elif is_same(found):
        st.subheader(f"Список тот же: {listed}")
        style.html("<p>Порог сдвинулся, а ответ не изменился. Значит, он стоит в пустом промежутке между обычным и "
                   "подозрительным поведением, и точное число здесь ничего не решает.</p>")
    elif not found.added and not found.gone:
        st.subheader(f"Операции те же, {now}, но дел {cases_now} вместо {cases_before}")
        style.html("<p>Подозрительные операции видны и так, зато связи между ними система теперь собирает "
                   "по-другому.</p>")
    else:
        st.subheader(f"Стало {text.plural(now, 'операция', 'операции', 'операций')} вместо {before}")
        style.html(f"<p>Добавились {len(found.added)}, ушли {len(found.gone)}. Дел {cases_now}, "
                   f"было {cases_before}.</p>")


def kinds(found: Shift) -> None:
    """Сколько дел каждого вида было и стало. Изменившиеся строки выделены."""
    now, before = cases(found.shifted), cases(found.usual)
    rows = [(f"**{NAMES[kind]}**", f"**{before[kind]}**", f"**{now[kind]}**") if now[kind] != before[kind] else
            (NAMES[kind], str(before[kind]), str(now[kind])) for kind in NAMES if now[kind] or before[kind]]
    if rows:
        numbers_table("kinds", ("Вид дела", "С нашими порогами", "С вашими"), rows)


def operations(found: Shift) -> None:
    """Операции, которые вошли в список или ушли из него, и причина."""
    rows = [(what, found.usual.transfers[item.id].score, found.shifted.transfers[item.id].score, item.id, item.amount,
             source.transfers[item.id].reasons[0])
            for what, items, source in (("ушла", found.gone, found.usual), ("добавилась", found.added, found.shifted))
            for item in items]
    if not rows:
        return
    table = pd.DataFrame(rows, columns=["Что", "Было", "Стало", "Операция", "Сумма, ₸", "Причина"])
    height = min(38 + 35 * len(table), 250)
    st.dataframe(with_risk_colors(table, ["Было", "Стало"], "Сумма, ₸"), hide_index=True, height=height, column_config={
        "Что": st.column_config.TextColumn(width=90), "Было": st.column_config.NumberColumn(width=60),
        "Стало": st.column_config.NumberColumn(width=60), "Операция": st.column_config.TextColumn(width=90),
        "Сумма, ₸": st.column_config.NumberColumn(width=95),
        "Причина": st.column_config.TextColumn(width=600)})


def on_known_answers(values: Values) -> None:
    """Станет ли система точнее с такими порогами: проверка на месяцах, к которым известны ответы."""
    now, usual = quality(values, state.rules_version()), state.quality()
    numbers_table("shifted_quality", ("Пороги", "Верных тревог", "Найдено"), [
        ("Наши", text.percent(usual.precision), text.percent(usual.recall)),
        ("Ваши", text.percent(now.precision), text.percent(now.recall)),
    ])
    style.note("Какая часть тревог верна и какая часть подозрительных операций найдена. Измерено на 20 выдуманных "
               "месяцах с известными ответами.")


def show() -> None:
    """Ползунки порогов и то, чем новый список отличается от обычного."""
    file = state.opened_or_demo()
    style.lead(f"Сдвиньте порог и посмотрите, как изменится список на проверку в файле {file.name}. Это проба: "
               "results.csv и другие страницы считаются по нашим порогам.")
    above = st.container()
    left, right = st.columns([2, 3], gap="large")
    with left:
        if has_numbers(file):
            style.note("Числа под ползунком: сколько операций будет в списке, если сдвинуть только этот порог. "
                       "Цветом выделено, где меняются операции или дела.")
        with st.container(key="knobs"):
            values, places = controls()
    is_counted = st.session_state.get("shift_counted") == state.fingerprint(file)
    if is_counted:
        numbers(file, places)
    is_moved = values != USUAL
    found = shifted(file.content, values, state.rules_version())
    with right, st.container(key="beside"):
        with above if state.is_phone() else st.container():  # на телефоне вывод виден раньше ползунков
            headline(found, is_moved)
        kinds(found)
        with st.container(horizontal=True):
            st.button("Вернуть наши пороги", icon=":material/undo:", on_click=reset, disabled=not is_moved)
            is_asked = st.button("Станет ли система точнее?", icon=":material/fact_check:", disabled=not is_moved)
        answer = st.container()
        operations(found)
    if not is_counted:  # в самом конце: ответ уже на экране, а числа считаются несколько секунд
        numbers(file, places)
    if is_asked:
        with answer:
            on_known_answers(values)
