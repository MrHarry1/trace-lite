"""Страница «Риски»: что проверить сначала. Дела, операции, счета и отметки аналитика."""

from collections import Counter
from collections.abc import Sequence
from html import escape

import pandas as pd
import streamlit as st

from trace_lite import text
from trace_lite.advice import advice_for, doubt
from trace_lite.analysis import Analysis
from trace_lite.codes import CHANNELS, NAMES
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.marks import CONFIRMED
from trace_lite.results import results_csv
from trace_lite.schemes.base import Scheme
from ui import charts, state, style
from ui.miniature import miniature
from ui.widgets import (
    account_summary,
    ask_for_file,
    case_doubt,
    choose_row,
    mark_button,
    shortened,
    transfers_table,
    why,
    with_risk_colors,
)

CASES, TO_ASK, OPERATIONS, ACCOUNTS, MARKED = "Дела", "Уточнить", "Операции", "Счета", state.MARKED
FIRST_CASES = 8
NOTHING_FOUND = "Ничего не нашлось. Уберите фильтр или измените запрос."
BESIDE = "ниже" if state.is_phone() else "справа"
ENOUGH = 5  # от стольких проверок доля в процентах уже что-то говорит


def header(analysis: Analysis, urgent: int, to_ask: int) -> None:
    """Главный вывод, уровни риска и выгрузка."""
    table = analysis.transactions
    counts = {level: int((table["risk_level"] == level).sum()) for level in (HIGH, MEDIUM, LOW)}
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    with left:
        others = (f" Ещё {text.plural(to_ask, 'дело', 'дела', 'дел')} с оценкой ниже 70: "
                  f"раздел «{TO_ASK}»." if to_ask else "")
        if counts[HIGH]:
            st.title(f"Проверить стоит {text.plural(counts[HIGH], 'операцию', 'операции', 'операций')} "
                     f"из {text.number(len(table))}")
            style.lead(("Они складываются в одно дело." if urgent == 1 else
                        f"Они складываются в {text.plural(urgent, 'дело', 'дела', 'дел')}: "
                        "связанные операции собраны вместе, начинайте с верхнего.") + others)
        else:
            st.title("Операций с высоким риском нет")
            style.lead(f"Ни одна оценка не дошла до 70.{others}")
    with right:
        st.download_button("Скачать results.csv", results_csv(analysis), "results.csv", "text/csv",
                           type="primary", on_click="ignore", width="stretch",
                           help="Две колонки: transaction_id и risk_score. Перед выдачей файл сверен с операциями.")
    style.html(style.levels_bar(counts))


# --- Дела ---------------------------------------------------------------------------------------


def urgent_cases(analysis: Analysis, schemes: Sequence[Scheme]) -> None:
    """Очередь дел с высоким риском, от самых важных. Сомнительные и уже проверенные стоят в конце."""
    if not schemes:
        st.info("Дел с высоким риском в этом файле нет.")
    doubtful = {scheme.id for scheme in schemes if analysis.opinion.doubts_case(scheme)}
    if doubtful:
        where = "оно стоит" if len(doubtful) == 1 else "они стоят"
        style.note(f"Обученная модель сомневается в {text.plural(len(doubtful), 'деле', 'делах', 'делах')} из "
                   f"{len(schemes)}: {where} после остальных.")
    checked = {scheme.id for scheme in schemes if scheme.id in state.outcomes()}
    if checked:
        style.note(f"Проверено дел: {len(checked)} из {len(schemes)}. Они стоят в конце списка.")
    cases(analysis, sorted(schemes, key=lambda scheme: (scheme.id in checked, scheme.id in doubtful)), CASES)


def unclear_cases(analysis: Analysis, schemes: Sequence[Scheme]) -> None:
    """Дела, где необычное есть, но для высокого риска его мало. Например, два города при обычной сумме."""
    opinion = analysis.opinion
    if not schemes and not opinion.extra:
        st.info("Дел с оценкой ниже 70 в этом файле нет.")
        return
    if schemes:
        style.note("Здесь что-то необычное уже есть, но для высокого риска этого мало. Оценку мы не завышаем, а сразу "
                   "пишем, что проверить: часто хватает одного вопроса владельцу счёта.")
        cases(analysis, schemes, TO_ASK)
    if opinion.extra:
        st.subheader("Заметила только обученная модель")
        style.note("Правилам признаков для высокого риска мало, а модель считает эти операции похожими на "
                   "подозрительные. Оценку это не меняет.")
        transfers_table(analysis, sorted((analysis.ledger.by_id[item] for item in opinion.extra),
                                         key=lambda item: -opinion.chances[item.id]))


def cases(analysis: Analysis, schemes: Sequence[Scheme], place: str) -> None:
    """Карточки дел. Если их много, сначала видны первые и отбор по виду схемы."""
    if len(schemes) > FIRST_CASES:
        kinds = Counter(scheme.kind for scheme in schemes)
        chosen = st.pills("Вид схемы", [kind for kind in NAMES if kind in kinds], selection_mode="multi",
                          label_visibility="collapsed",
                          format_func=lambda kind: f"{NAMES[kind]} {kinds[kind]}", key=f"kinds_{place}")
        schemes = [scheme for scheme in schemes if not chosen or scheme.kind in chosen]
    shown = st.session_state.setdefault("shown", {})
    limit = shown.get(place, FIRST_CASES)
    for scheme in schemes[:limit]:
        case(analysis, scheme)
    if len(schemes) > limit:
        st.button(f"Показать ещё {len(schemes) - limit}", on_click=shown.update, kwargs={place: len(schemes)})


def case(analysis: Analysis, scheme: Scheme) -> None:
    """Карточка дела."""
    found, why_not_high = analysis.riskiest(scheme), doubt(analysis, scheme)
    explained = (f"<p><b>Почему не высокий риск.</b> {escape(why_not_high)}</p>"
                 f"<p><b>Что проверить.</b> {escape(advice_for(scheme).check)}</p>" if why_not_high else "")
    explained += case_doubt(analysis, scheme)
    with st.container(border=True, key=f"case_{scheme.id}"):
        style.html(
            f'<article class="t-case"><b style="color:{style.TEXT[found.level]}">{found.score}<small>из 100</small></b>'
            f"{miniature(analysis, scheme)}"
            f"<div><h3>{escape(scheme.name)}</h3><p>{escape(scheme.story)}</p>{explained}</div>"
            f"<dl><dt>{text.money(scheme.amount)}</dt><dd>{text.moment(scheme.started)}</dd></dl></article>")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            if st.button("Открыть на графе", key=f"open_{scheme.id}", icon=":material/account_tree:"):
                state.show_case(scheme.id)
                st.switch_page("ui/pages/graph.py")
            mark_button(scheme.id, "дело", found.score, scheme.story)


# --- Операции -----------------------------------------------------------------------------------


def operations(analysis: Analysis) -> None:
    """Операции по убыванию риска и разбор выбранной."""
    table = analysis.transactions.sort_values(["risk_score", "amount"], ascending=False)
    table = filtered(table, ["transaction_id", "sender_account", "receiver_account", "city"], "operations")
    if table.empty:
        st.info(NOTHING_FOUND)
        return
    left, right = st.columns([5, 3], gap="large")
    with left:
        style.note(f"Нажмите на строку, {BESIDE} появится разбор оценки.")
        table = shortened(table)
        chosen = choose_row(
            "operations", table, with_risk_colors(table, "risk_score", "amount"), "transaction_id", height=620,
            column_order=["risk_score", "transaction_id", "timestamp", "sender_account", "receiver_account",
                          "amount", "reasons"],
            column_config={
                "risk_score": st.column_config.NumberColumn("Риск"), "transaction_id": "Операция",
                "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM HH:mm"),
                "sender_account": "Отправитель", "receiver_account": "Получатель",
                "amount": st.column_config.NumberColumn("Сумма, ₸"),
                "reasons": st.column_config.TextColumn("Причины", width="large"),
            })
    with right:
        operation(analysis, chosen)


def operation(analysis: Analysis, item_id: str) -> None:
    """Из чего сложилась оценка одной операции."""
    item, found = analysis.ledger.by_id[item_id], analysis.transfers[item_id]
    st.subheader(f"Операция {item.id}")
    style.html(style.score(found))
    details = f"{text.moment(item.time)}, {item.city}, {CHANNELS.get(item.channel, f'канал {item.channel}')}"
    style.html(f'<p class="t-lead">{escape(item.sender)} → {escape(item.receiver)}, '
               f'<b>{text.money(item.amount)}</b><br><span class="t-note">{escape(details)}</span></p>')
    why(found)
    if about := analysis.opinion.about(item.id):
        style.html(f"<p><b>Второе мнение.</b> {escape(about)}</p>")
    st.plotly_chart(charts.history_figure(analysis, item), theme=None, config={"displayModeBar": False},
                    key=f"history_{item.id}")
    usual = analysis.features.usual(item)
    whose = "обычная сумма счёта" if usual.is_own else "обычная сумма по файлу"
    style.note(f"Все суммы, которые отправлял {item.sender}. Выбранная операция обведена, "
               f"пунктиром показана {whose}: {text.money(usual.amount)}.")
    with st.container(horizontal=True):
        schemes = analysis.schemes_with(item.id)
        for scheme in schemes:  # операция бывает сразу в двух делах: например, в цепочке и в серии ниже порога
            name = "Открыть дело" if len(schemes) == 1 else f"Открыть дело «{scheme.name}»"
            if st.button(name, key=f"operation_{scheme.id}", icon=":material/account_tree:"):
                state.show_case(scheme.id)
                st.switch_page("ui/pages/graph.py")
        if st.button("Открыть счёт отправителя", key="operation_account"):
            state.show_account(item.sender)
            st.switch_page("ui/pages/graph.py")
        mark_button(item.id, "операция", found.score, found.reasons[0])


# --- Счета --------------------------------------------------------------------------------------


def accounts(analysis: Analysis) -> None:
    """Счета по убыванию риска и разбор выбранного."""
    table = filtered(analysis.account_table, ["account", "role"], "accounts")
    if table.empty:
        st.info(NOTHING_FOUND)
        return
    left, right = st.columns([5, 3], gap="large")
    with left:
        style.note(f"Нажмите на строку, {BESIDE} появятся причины оценки.")
        table = shortened(table)
        chosen = choose_row(
            "accounts", table, with_risk_colors(table, "risk_score", "received", "sent"), "account", height=620,
            column_order=["risk_score", "account", "role", "received", "sent", "transfers", "reasons"],
            column_config={
                "risk_score": st.column_config.NumberColumn("Риск"), "account": "Счёт", "role": "Роль",
                "received": st.column_config.NumberColumn("Получил, ₸"),
                "sent": st.column_config.NumberColumn("Отправил, ₸"),
                "transfers": "Операций", "reasons": st.column_config.TextColumn("Причины", width="large"),
            })
    with right:
        account(analysis, chosen)


def account(analysis: Analysis, name: str) -> None:
    """Почему у счёта такая оценка и куда идти дальше."""
    found = analysis.accounts[name]
    st.subheader(f"Счёт {name}")
    account_summary(analysis, name)
    why(found)
    with st.container(horizontal=True):
        if st.button("Открыть на графе", key="account_graph", icon=":material/account_tree:"):
            state.show_account(name)
            st.switch_page("ui/pages/graph.py")
        mark_button(name, "счёт", found.score, found.reasons[0])


def filtered(table: pd.DataFrame, columns: list[str], key: str) -> pd.DataFrame:
    """Поиск по словам и отбор по уровню риска."""
    left, right = st.columns([2, 3], vertical_alignment="bottom")
    query = left.text_input("Поиск", placeholder="Счёт или номер операции",
                            **state.keep_value(f"{key}_query", "")).strip().lower()
    levels = right.pills("Уровень риска", [HIGH, MEDIUM, LOW], selection_mode="multi",
                         **state.keep_value(f"{key}_levels", []))
    if levels:
        table = table[table["risk_level"].isin(levels)]
    if query:
        found = table[columns].apply(lambda column: column.str.lower().str.contains(query, regex=False))
        table = table[found.any(axis=1)]
    return table


# --- Отметки ------------------------------------------------------------------------------------


def marked(analysis: Analysis) -> None:
    """Журнал того, что аналитик решил проверить, и разбор выбранной строки."""
    table = state.marks_table(analysis)
    kept = "" if state.marks_error() else " Отметки хранятся на этом компьютере и останутся после перезапуска."
    if table.empty:
        st.info(f"Пока ничего не отмечено. Нажмите «Отметить для проверки» у дела, операции или счёта.{kept}")
        return
    style.lead(progress(table["итог"].tolist()))
    left, right = st.columns([5, 3], gap="large")
    with left:
        style.note(f"Нажмите на строку, чтобы продолжить проверку.{kept}")
        chosen = choose_row(
            "marks", table, with_risk_colors(table, "оценка"), "номер",
            column_order=["оценка", "что", "итог", "почему", "отмечено"],
            column_config={
                "что": "Что отмечено", "оценка": st.column_config.NumberColumn("Оценка"), "итог": "Итог",
                "почему": st.column_config.TextColumn("Почему", width="large"),
                "отмечено": st.column_config.DatetimeColumn("Отмечено", format="DD.MM.YYYY HH:mm")})
        st.download_button("Скачать список", table.drop(columns="номер").to_csv(index=False).encode("utf-8-sig"),
                           "trace-lite-marks.csv", "text/csv", icon=":material/download:", on_click="ignore")
    with right:
        details(analysis, chosen)


def progress(outcomes: Sequence[str]) -> str:
    """Сколько отметок уже проверено и как часто подозрение подтверждалось."""
    checked = [outcome for outcome in outcomes if outcome != state.IN_PROGRESS]
    if not checked:
        return ("Когда закончите проверку, ответьте, подтвердилось ли подозрение. Оценку ответ не меняет, зато будет "
                "видно, сколько тревог верны на ваших данных.")
    right = checked.count(CONFIRMED)
    share = f", это {text.percent(right / len(checked))}" if len(checked) >= ENOUGH else ""
    return (f"Проверено {len(checked)} из {len(outcomes)}. Подозрение подтвердилось: {right} из {len(checked)}{share}. "
            "Оценку эти ответы не меняют.")


def details(analysis: Analysis, item: str) -> None:
    """Разбор отмеченного дела, операции или счёта."""
    scheme = next((scheme for scheme in analysis.schemes if scheme.id == item), None)
    if scheme:
        case_details(analysis, scheme)
    elif item in analysis.transfers:
        operation(analysis, item)
    elif item in analysis.accounts:
        account(analysis, item)
    else:  # отметку поставила прежняя версия программы
        style.note(f"Дела {item} в этой версии программы нет: связи между операциями могли пересчитаться.")
        mark_button(item, "дело", 0, "")


def case_details(analysis: Analysis, scheme: Scheme) -> None:
    """Дело в узкой колонке: оценка, история и что проверить."""
    found = analysis.riskiest(scheme)
    st.subheader(scheme.name)
    style.html(style.score(found))
    style.html(f"<p>{escape(scheme.story)}</p><p><b>Что проверить.</b> {escape(advice_for(scheme).check)}</p>"
               f"{case_doubt(analysis, scheme)}")
    with st.container(horizontal=True):
        if st.button("Открыть на графе", key="marked_case", icon=":material/account_tree:"):
            state.show_case(scheme.id)
            st.switch_page("ui/pages/graph.py")
        mark_button(scheme.id, "дело", found.score, scheme.story)


current = state.opened()
if current is None:
    ask_for_file()
else:
    analysis = current.analysis
    urgent = [scheme for scheme in analysis.schemes if analysis.riskiest(scheme).level == HIGH]
    unclear = [scheme for scheme in analysis.schemes if analysis.riskiest(scheme).level != HIGH]
    header(analysis, len(urgent), len(unclear))
    st.space("small")
    counts = {CASES: len(urgent), TO_ASK: len(unclear), MARKED: len(state.marks())}
    sections = {
        CASES: lambda: urgent_cases(analysis, urgent),
        TO_ASK: lambda: unclear_cases(analysis, unclear),
        OPERATIONS: lambda: operations(analysis),
        ACCOUNTS: lambda: accounts(analysis),
        MARKED: lambda: marked(analysis),
    }
    section = st.segmented_control(
        "Что показать", list(sections), label_visibility="collapsed",
        format_func=lambda name: f"{name} {counts[name]}" if counts.get(name) else name,
        **state.keep("risk_section", list(sections)))
    sections[section or CASES]()
