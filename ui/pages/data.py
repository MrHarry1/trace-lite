"""Страница «Данные»: загрузка файла, его проверка и общие показатели."""

import csv

import pandas as pd
import streamlit as st

from trace_lite import text
from trace_lite.config import HIGH
from trace_lite.loading import COLUMNS
from ui import charts, state, style
from ui.widgets import shortened, spaced

EXAMPLE = "T000433"  # с этой операции начинается дело, которое стоит в демо-файле первым


@st.cache_data
def example() -> dict[str, str]:
    """Строка демо-файла как есть: пример в таблице не может разойтись с данными."""
    with state.DEMO.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    return next((row for row in rows if row["transaction_id"] == EXAMPLE), rows[0])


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

    # Excel здесь только для того, чтобы объяснить, как сохранить его в CSV: иначе браузер откажет молча.
    st.file_uploader("CSV с транзакциями", type=["csv", "txt", "xlsx", "xls"], key=key, on_change=opened)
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
        with st.container(key="columns"):
            st.table(pd.DataFrame({
                "Колонка": COLUMNS.keys(), "Что в ней": COLUMNS.values(),
                "Пример": [example()[name] for name in COLUMNS],
            }).set_index("Колонка"))
        style.note(f"Пример: операция {example()['transaction_id']} из демо-файла. Без любой из этих колонок файл "
                   "не откроется, и вы увидите, какой не хватает.")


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
        ("Период", text.period(first, last)),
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
        if state.marks() and st.button(f"Продолжить с отметок: {len(state.marks())}", icon=":material/bookmark:"):
            state.show_marks()
            st.switch_page("ui/pages/risks.py")
        style.note(f"{text.plural(high, 'операция', 'операции', 'операций')} с высоким риском: от 70 из 100.")

    st.subheader("Операции по дням")
    st.plotly_chart(charts.days_figure(table), theme=None, config={"displayModeBar": False}, key="days")
    st.subheader("Все операции файла")
    st.dataframe(
        spaced(shortened(table[list(COLUMNS)], "Остальные можно найти поиском на странице «Риски»."), "amount"),
        hide_index=True, height=420,
        column_config={
            "transaction_id": "Операция",
            "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM.YYYY HH:mm"),
            "sender_account": "Отправитель", "receiver_account": "Получатель",
            "amount": st.column_config.NumberColumn("Сумма, ₸"),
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
