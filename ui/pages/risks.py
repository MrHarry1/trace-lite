"""Страница «Риски»: что проверить сначала. Дела, операции, счета и отметки аналитика."""

from collections import Counter
from html import escape

import pandas as pd
import streamlit as st

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.codes import NAMES
from trace_lite.config import HIGH, LEVEL_HIGH, LOW, MEDIUM
from trace_lite.results import results_csv
from trace_lite.schemes.base import Scheme
from ui import charts, state, style
from ui.miniature import miniature
from ui.widgets import account_summary, ask_for_file, clicked_row, mark_button, shortened, with_risk_colors

FIRST_CASES = 8
NOTHING_FOUND = "Ничего не нашлось. Уберите фильтр или измените запрос."


def header(analysis: Analysis) -> None:
    """Главный вывод, уровни риска и выгрузка."""
    table = analysis.transactions
    counts = {level: int((table["risk_level"] == level).sum()) for level in (HIGH, MEDIUM, LOW)}
    urgent = sum(analysis.riskiest(scheme).score >= LEVEL_HIGH for scheme in analysis.schemes)
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    with left:
        if counts[HIGH]:
            st.title(f"Проверить стоит {text.plural(counts[HIGH], 'операцию', 'операции', 'операций')} "
                     f"из {text.number(len(table))}")
            style.lead(f"Они складываются в {text.plural(urgent, 'дело', 'дела', 'дел')}: "
                       "связанные операции собраны вместе, начинайте с верхнего.")
        else:
            st.title("Операций с высоким риском нет")
            style.lead("Ни одна оценка не дошла до 70. Остальные можно посмотреть в разделе «Операции».")
    with right:
        st.download_button("Скачать results.csv", results_csv(analysis), "results.csv", "text/csv",
                           type="primary", on_click="ignore", width="stretch",
                           help="Две колонки: transaction_id и risk_score. Перед выдачей файл сверен с операциями.")
    style.html(style.levels_bar(counts))


# --- Дела ---------------------------------------------------------------------------------------


def cases(analysis: Analysis) -> None:
    """Очередь дел от самых важных."""
    if not analysis.schemes:
        st.info("Связанных подозрительных операций в этом файле не нашлось.")
        return
    kinds = Counter(scheme.kind for scheme in analysis.schemes)
    chosen = st.pills("Вид схемы", list(kinds), selection_mode="multi", label_visibility="collapsed",
                      format_func=lambda kind: f"{NAMES[kind]} {kinds[kind]}")
    schemes = [scheme for scheme in analysis.schemes if not chosen or scheme.kind in chosen]
    limit = st.session_state.get("cases_shown", FIRST_CASES)
    for scheme in schemes[:limit]:
        case(analysis, scheme)
    if len(schemes) > limit:
        st.button(f"Показать ещё {len(schemes) - limit}", on_click=st.session_state.update,
                  kwargs={"cases_shown": len(schemes)})


def case(analysis: Analysis, scheme: Scheme) -> None:
    """Карточка дела."""
    found = analysis.riskiest(scheme)
    with st.container(border=True, key=f"case_{scheme.id}"):
        style.html(
            f'<article class="t-case"><b style="color:{style.TEXT[found.level]}">{found.score}<small>из 100</small></b>'
            f"{miniature(analysis, scheme)}"
            f"<div><h3>{escape(scheme.name)}</h3><p>{escape(scheme.story)}</p></div>"
            f"<dl><dt>{text.money(scheme.amount)}</dt><dd>{text.moment(scheme.started)}</dd></dl></article>")
        with st.container(horizontal=True):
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
        style.note("Нажмите на строку, чтобы увидеть разбор оценки.")
        table = shortened(table)
        picked = st.dataframe(
            with_risk_colors(table, "risk_score"), hide_index=True, height=620, key="operations_table",
            on_select="rerun", selection_mode="single-cell",
            column_order=["risk_score", "transaction_id", "timestamp", "sender_account", "receiver_account",
                          "amount", "reasons"],
            column_config={
                "risk_score": st.column_config.NumberColumn("Риск"), "transaction_id": "Операция",
                "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM HH:mm"),
                "sender_account": "Отправитель", "receiver_account": "Получатель",
                "amount": st.column_config.NumberColumn("Сумма, ₸", format="localized"),
                "reasons": st.column_config.TextColumn("Причины", width="large"),
            })
    with right:
        operation(analysis, clicked_row(picked, table)["transaction_id"])


def operation(analysis: Analysis, item_id: str) -> None:
    """Из чего сложилась оценка одной операции."""
    item, found = analysis.ledger.by_id[item_id], analysis.transfers[item_id]
    st.subheader(f"Операция {item.id}")
    style.html(style.score(found))
    details = f"{text.moment(item.time)}, {item.city}, канал {item.channel}"
    style.html(f'<p class="t-lead">{escape(item.sender)} → {escape(item.receiver)}, '
               f'<b>{text.money(item.amount)}</b><br><span class="t-note">{escape(details)}</span></p>')
    style.html(style.reasons(found))
    st.plotly_chart(charts.history_figure(analysis, item), theme=None, config={"displayModeBar": False},
                    key=f"history_{item.id}")
    usual = analysis.features.usual(item)
    whose = "обычная сумма счёта" if usual.is_own else "обычная сумма по файлу"
    style.note(f"Все суммы, которые отправлял {item.sender}. Выбранная операция обведена, "
               f"пунктиром показана {whose}: {text.money(usual.amount)}.")
    with st.container(horizontal=True):
        scheme = next((found for found in analysis.schemes if item.id in found.transfer_ids), None)
        if scheme and st.button("Открыть дело", key="operation_case", icon=":material/account_tree:"):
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
        style.note("Нажмите на строку, чтобы увидеть причины оценки.")
        table = shortened(table)
        picked = st.dataframe(
            with_risk_colors(table, "risk_score"), hide_index=True, height=620, key="accounts_table",
            on_select="rerun", selection_mode="single-cell",
            column_order=["risk_score", "account", "role", "received", "sent", "transfers", "reasons"],
            column_config={
                "risk_score": st.column_config.NumberColumn("Риск"), "account": "Счёт", "role": "Роль",
                "received": st.column_config.NumberColumn("Получил, ₸", format="localized"),
                "sent": st.column_config.NumberColumn("Отправил, ₸", format="localized"),
                "transfers": "Операций", "reasons": st.column_config.TextColumn("Причины", width="large"),
            })
    with right:
        account(analysis, clicked_row(picked, table)["account"])


def account(analysis: Analysis, name: str) -> None:
    """Почему у счёта такая оценка и куда идти дальше."""
    found = analysis.accounts[name]
    st.subheader(f"Счёт {name}")
    account_summary(analysis, name)
    style.html(style.reasons(found))
    with st.container(horizontal=True):
        if st.button("Открыть на графе", key="account_graph", icon=":material/account_tree:"):
            state.show_account(name)
            st.switch_page("ui/pages/graph.py")
        mark_button(name, "счёт", found.score, found.reasons[0])


def filtered(table: pd.DataFrame, columns: list[str], key: str) -> pd.DataFrame:
    """Поиск по словам и отбор по уровню риска."""
    left, right = st.columns([2, 3], vertical_alignment="bottom")
    query = left.text_input("Поиск", placeholder="Счёт или номер операции", key=f"{key}_query").strip().lower()
    levels = right.pills("Уровень риска", [HIGH, MEDIUM, LOW], selection_mode="multi", key=f"{key}_levels")
    if levels:
        table = table[table["risk_level"].isin(levels)]
    if query:
        found = table[columns].apply(lambda column: column.str.lower().str.contains(query, regex=False))
        table = table[found.any(axis=1)]
    return table


# --- Отметки ------------------------------------------------------------------------------------


def marked() -> None:
    """Журнал того, что аналитик решил проверить."""
    table = state.marks_table()
    if table.empty:
        st.info("Пока ничего не отмечено. Нажмите «Отметить для проверки» у дела, операции или счёта.")
        return
    st.dataframe(table, hide_index=True, column_config={
        "номер": "Номер", "что": "Что это", "оценка": "Оценка",
        "почему": st.column_config.TextColumn("Почему", width="large"),
        "отмечено": st.column_config.DatetimeColumn("Отмечено", format="DD.MM.YYYY HH:mm")})
    st.download_button("Скачать список", table.to_csv(index=False).encode("utf-8-sig"), "trace-lite-marks.csv",
                       "text/csv", on_click="ignore")


current = state.opened()
if current is None:
    ask_for_file()
else:
    header(current.analysis)
    st.space("small")
    sections = {
        "Дела": lambda: cases(current.analysis),
        "Операции": lambda: operations(current.analysis),
        "Счета": lambda: accounts(current.analysis),
        "Отмеченные": marked,
    }
    section = st.segmented_control("Что показать", list(sections), label_visibility="collapsed",
                                   **state.keep("risk_section", list(sections)))
    sections[section or "Дела"]()
