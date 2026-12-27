"""Страница «Данные»: загрузка файла, его проверка и общие показатели."""

import pandas as pd
import streamlit as st

from trace_lite import text
from trace_lite.config import HIGH
from trace_lite.loading import COLUMNS
from ui import charts, state, style

EXAMPLES = {
    "transaction_id": "T000433", "timestamp": "2026-11-15 14:12:32", "sender_account": "ACC0214",
    "receiver_account": "ACC0127", "amount": "752000", "channel": "mobile", "city": "Актобе",
    "sender_account_age_days": "388",
}


def upload(place: str) -> None:
    """Поле загрузки и кнопка с демо-файлом."""
    attempt = st.session_state.setdefault("upload_attempt", 0)
    key = f"{place}_{attempt}"

    def opened() -> None:
        file = st.session_state[key]
        if file is not None:
            state.open_file(file.name, file.getvalue())
            # Новый ключ даёт пустое поле: кнопка «Выбрать файл» снова на месте, даже если файл не подошёл.
            st.session_state["upload_attempt"] = attempt + 1

    st.file_uploader("CSV с транзакциями", type=["csv", "txt"], key=key, on_change=opened)
    st.button("Открыть демо-файл организаторов", on_click=state.open_demo, key=f"{place}_demo",
              type="primary" if place == "first" else "secondary")


def welcome() -> None:
    """Первый экран: что делает система и что ей нужно."""
    left, right = st.columns([5, 4], gap="large")
    with left:
        st.title("Куда ушли деньги?")
        style.lead("Загрузите список операций. TRACE Lite найдёт подозрительные переводы, объяснит каждую оценку "
                   "и покажет путь денег между счетами.")
        st.space("small")
        if "error" in st.session_state:
            st.error(st.session_state["error"])
        upload("first")
    with right:
        st.subheader("Какие колонки нужны в файле")
        st.table(pd.DataFrame({
            "Колонка": COLUMNS.keys(), "Что в ней": COLUMNS.values(),
            "Пример": [EXAMPLES[name] for name in COLUMNS],
        }).set_index("Колонка"))
        style.note("Без любой из этих колонок файл не откроется, и вы увидите, какой не хватает.")


def overview(file: state.Opened) -> None:
    """Что лежит в открытом файле."""
    table, problems = file.analysis.transactions, file.loaded.problems
    first, last = table["timestamp"].min(), table["timestamp"].max()
    high = int((table["risk_level"] == HIGH).sum())

    st.title(f"Файл {file.name} прочитан")
    style.facts([
        ("Операций", text.number(len(table))),
        ("Счетов", text.number(len(file.analysis.accounts))),
        ("Общая сумма", text.money(table["amount"].sum())),
        ("Период", f"{text.day(first)} – {text.day(last)}"),
        ("Строк с ошибками", text.number(len(problems))),
    ])
    if len(problems):
        many = text.plural(len(problems), "строка пропущена", "строки пропущены", "строк пропущено")
        st.warning(f"{many}, остальные операции оценены. Причины в таблице ниже.")
        st.dataframe(problems, hide_index=True, column_config={
            "строка": st.column_config.NumberColumn("Строка файла", width="small"),
            "операция": "Операция", "причина": "Почему пропущена"})
    st.space("small")
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button("Посмотреть риски", type="primary"):
            st.switch_page("ui/pages/risks.py")
        style.note(f"{text.plural(high, 'операция', 'операции', 'операций')} с оценкой 70 и выше.")

    st.subheader("Операции по дням")
    st.plotly_chart(charts.days_figure(table), theme=None, config={"displayModeBar": False}, key="days")
    st.subheader("Все операции файла")
    st.dataframe(
        table[list(COLUMNS)], hide_index=True, height=420,
        column_config={
            "transaction_id": "Операция",
            "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM.YYYY HH:mm"),
            "sender_account": "Отправитель", "receiver_account": "Получатель",
            "amount": st.column_config.NumberColumn("Сумма, ₸", format="localized"),
            "channel": "Канал", "city": "Город",
            "sender_account_age_days": st.column_config.NumberColumn("Возраст счёта, дней", format="%d"),
        })
    with st.expander("Открыть другой файл"):
        upload("next")


current = state.opened()
if current is None:
    welcome()
else:
    overview(current)
