"""Состояние работы: открытый файл, выбранное дело или счёт и отметки аналитика."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from trace_lite import Analysis, CsvError, analyze, load_transactions
from trace_lite.loading import Loaded
from trace_lite.marks import Mark, MarkBook, MarksError
from trace_lite.network import Group, View, network_view, risk_groups
from trace_lite.quality import Quality, Selection, compare_selections, measure

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data" / "transactions.csv"
MARKS = ROOT / "marks"  # только на этом компьютере, в репозиторий не попадает
MARKED = "Отмеченные"  # раздел со списком отметок на странице «Риски»


@dataclass(frozen=True)
class Opened:
    """Открытый файл и результат его анализа."""

    name: str
    content: bytes
    loaded: Loaded
    analysis: Analysis

    def network(self) -> tuple[list[Group], View]:
        """Группы риска и вся сеть. Считаются один раз, когда понадобятся."""
        return _network(self.content)


@st.cache_resource(max_entries=4, show_spinner="Проверяю файл и ищу связи между операциями")
def _process(content: bytes) -> tuple[Loaded, Analysis]:
    loaded = load_transactions(content)
    return loaded, analyze(loaded.transactions)


@st.cache_resource(max_entries=4, show_spinner="Раскладываю сеть")
def _network(content: bytes) -> tuple[list[Group], View]:
    _, analysis = _process(content)
    return risk_groups(analysis), network_view(analysis)


@st.cache_resource(max_entries=4, show_spinner=False)
def _mark_book(content: bytes, folder: Path) -> MarkBook:
    loaded, _ = _process(content)
    return MarkBook(folder, loaded.transactions)


@st.cache_resource(show_spinner="Проверяю систему на 20 выдуманных месяцах, это займёт несколько секунд")
def quality() -> Quality:
    """Точность и полнота на своих размеченных данных."""
    return measure()


@st.cache_resource(show_spinner="Сравниваю способы проверки на 20 выдуманных месяцах, это займёт несколько секунд")
def selections() -> dict[int | str, Selection]:
    """Сколько проверок и находок даёт каждая граница оценки и простые правила."""
    return compare_selections()


def is_phone() -> bool:
    """Открыта ли страница на телефоне. Графу там нужен другой рисунок, а ширину окна сервер не знает."""
    return "Mobi" in (st.context.headers.get("User-Agent") or "")


def open_file(name: str, content: bytes) -> None:
    """Запоминает файл. Если он не читается, запоминает причину."""
    for key in ("file", "error", "case", "account", "group", "marks", "marks_error", "drafts", "shown"):
        st.session_state.pop(key, None)
    try:
        _process(content)
    except CsvError as error:
        st.session_state["error"] = f"{name}: {error}"
        return
    st.session_state["file"] = (name, content)
    try:
        st.session_state["marks"] = _mark_book(content, MARKS).load()
    except MarksError as error:
        st.session_state["marks_error"] = str(error)


def open_demo() -> None:
    """Открывает демо-файл организаторов."""
    open_file(DEMO.name, DEMO.read_bytes())


def opened() -> Opened | None:
    """Текущий файл или None, если его ещё не загрузили."""
    if "file" not in st.session_state:
        return None
    name, content = st.session_state["file"]
    return Opened(name, content, *_process(content))


def demo() -> Opened:
    """Демо-файл организаторов: на нём работает страница «Испытание»."""
    content = DEMO.read_bytes()
    return Opened(DEMO.name, content, *_process(content))


def opened_or_demo() -> Opened:
    """Текущий файл, а если его нет, то демо-файл: странице «Метод» нужны живые примеры."""
    return opened() or demo()


def keep(name: str, options: Sequence[object]) -> dict[str, object]:
    """Настройки виджета, выбор в котором не теряется при переходе между страницами."""
    if st.session_state.get(name) not in options:
        st.session_state[name] = options[0]
    st.session_state[f"{name}_widget"] = st.session_state[name]
    return {"key": f"{name}_widget", "on_change": _remember, "args": (name,)}


def keep_number(name: str, first: int) -> dict[str, object]:
    """То же для числа в поле или на ползунке: сначала там стоит first."""
    st.session_state[f"{name}_widget"] = st.session_state.setdefault(name, first)
    return {"key": f"{name}_widget", "on_change": _remember, "args": (name,)}


def _remember(name: str) -> None:
    value = st.session_state[f"{name}_widget"]
    if value is not None:
        st.session_state[name] = value


def marks() -> dict[str, Mark]:
    """Отметки аналитика: номер дела, счёта или операции и сама отметка."""
    return st.session_state.setdefault("marks", {})


def marks_error() -> str | None:
    """Почему отметки не прочитались или не сохранились."""
    return st.session_state.get("marks_error")


def toggle_mark(item: str, kind: str, score: int, reason: str) -> None:
    """Ставит отметку или снимает её и сразу сохраняет список на диск."""
    mark = None if item in marks() else Mark(kind, score, reason, datetime.now().replace(microsecond=0))
    _, content = st.session_state["file"]
    try:
        st.session_state["marks"] = _mark_book(content, MARKS).change(item, mark)
        st.session_state.pop("marks_error", None)
    except MarksError as error:  # на диск не вышло, но на экране всё должно работать
        st.session_state["marks_error"] = str(error)
        marks().pop(item, None)
        if mark:
            marks()[item] = mark


def marks_table(analysis: Analysis) -> pd.DataFrame:
    """Журнал отметок для показа и выгрузки. Номер дела технический, поэтому вместо него название и операции."""
    schemes, rows = {scheme.id: scheme for scheme in analysis.schemes}, []
    for item, mark in marks().items():
        scheme, kind = schemes.get(item), mark.kind.capitalize()
        name = f"{kind}: {scheme.name}" if scheme else f"{kind} {item}"
        transfers = [one.id for one in scheme.transfers] if scheme else [item] if item in analysis.transfers else []
        rows.append((item, name, mark.score, mark.reason, ", ".join(transfers), mark.time))
    return pd.DataFrame(rows, columns=["номер", "что", "оценка", "почему", "операции", "отмечено"])


def show_marks() -> None:
    """Выбирает список отметок, который откроет страница «Риски»."""
    st.session_state["risk_section"] = MARKED


def show_case(case_id: str) -> None:
    """Выбирает дело, которое откроет страница «Граф»."""
    st.session_state["graph_mode"] = "Дело"
    st.session_state["case"] = case_id


def show_account(account: str) -> None:
    """Выбирает счёт, который откроет страница «Граф»."""
    st.session_state["graph_mode"] = "Счёт"
    st.session_state["account"] = account
