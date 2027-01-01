"""Состояние работы: открытый файл, выбранное дело или счёт и отметки аналитика."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from trace_lite import Analysis, CsvError, analyze, load_transactions
from trace_lite.loading import Loaded
from trace_lite.marks import Mark, MarkBook, MarksError, apply
from trace_lite.network import Group, View, network_view, risk_groups
from trace_lite.quality import Quality, Selection, compare_selections, measure

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data" / "transactions.csv"
MARKS = ROOT / "marks"  # только на этом компьютере, в репозиторий не попадает
MARKED = "Отмеченные"  # раздел со списком отметок на странице «Риски»
IN_PROGRESS = "проверяется"  # итог отметки, пока аналитик не ответил, подтвердилось ли подозрение
THRESHOLDS = "Сдвинуть пороги"  # вторая часть страницы «Испытание»
TRIAL_FILE = "испытание.csv"  # файл, в который страница «Испытание» спрятала схему
OF_ONE_FILE = (  # всё, что относится к открытому файлу и не должно достаться следующему
    "file", "error", "case", "account", "group", "marks", "marks_error", "unsaved", "drafts", "shown", "before_trial",
    "operations_query", "operations_levels", "operations_row", "accounts_query", "accounts_levels", "accounts_row",
    "marks_row")


@dataclass(frozen=True)
class Opened:
    """Открытый файл и результат его анализа."""

    name: str
    content: bytes
    loaded: Loaded
    analysis: Analysis

    def network(self) -> tuple[list[Group], View]:
        """Группы риска и вся сеть. Считаются один раз, когда понадобятся."""
        return _network(self.content, rules_version())


def rules_version() -> int:
    """Меняется вместе с кодом анализа и входит в ключ всех расчётов.

    Если при открытой программе поправить порог в config.py, всё посчитается заново без перезапуска.
    """
    files = (path for path in (ROOT / "trace_lite").rglob("*") if path.suffix in (".py", ".json"))
    return hash(tuple(sorted((str(path), path.stat().st_mtime_ns) for path in files)))


def fingerprint(file: Opened) -> tuple[int, int]:
    """По этой паре видно, что и файл, и правила прежние."""
    return hash(file.content), rules_version()


def _process(content: bytes) -> tuple[Loaded, Analysis]:
    return _analyzed(content, rules_version())


@st.cache_resource(max_entries=4, show_spinner="Проверяю файл и ищу связи между операциями")
def _analyzed(content: bytes, rules: int) -> tuple[Loaded, Analysis]:
    loaded = load_transactions(content)
    return loaded, analyze(loaded.transactions)


@st.cache_resource(max_entries=4, show_spinner="Раскладываю сеть")
def _network(content: bytes, rules: int) -> tuple[list[Group], View]:
    _, analysis = _analyzed(content, rules)
    return risk_groups(analysis), network_view(analysis)


@st.cache_resource(max_entries=4, show_spinner=False)
def _mark_book(content: bytes, folder: Path, rules: int) -> MarkBook:
    loaded, _ = _analyzed(content, rules)
    return MarkBook(folder, loaded.transactions)


def quality() -> Quality:
    """Точность и полнота на своих размеченных данных."""
    return _quality(rules_version())


@st.cache_resource(max_entries=2,
                   show_spinner="Проверяю систему на 20 выдуманных месяцах, это займёт несколько секунд")
def _quality(rules: int) -> Quality:
    return measure()


def selections() -> dict[int | str, Selection]:
    """Сколько проверок и находок даёт каждая граница оценки и простые правила."""
    return _selections(rules_version())


@st.cache_resource(max_entries=2,
                   show_spinner="Сравниваю способы проверки на 20 выдуманных месяцах, это займёт несколько секунд")
def _selections(rules: int) -> dict[int | str, Selection]:
    return compare_selections()


def is_phone() -> bool:
    """Открыта ли страница на телефоне. Графу там нужен другой рисунок, а ширину окна сервер не знает."""
    return "Mobi" in (st.context.headers.get("User-Agent") or "")


def open_file(name: str, content: bytes) -> None:
    """Запоминает файл. Если он не читается, запоминает причину."""
    for key in OF_ONE_FILE:
        st.session_state.pop(key, None)
    try:
        _process(content)
    except CsvError as error:
        st.session_state["error"] = f"{name}: {error}"
        return
    st.session_state["file"] = (name, content)
    try:
        st.session_state["marks"] = _mark_book(content, MARKS, rules_version()).load()
    except MarksError as error:
        st.session_state["marks_error"] = str(error)


def open_demo() -> None:
    """Открывает демо-файл организаторов."""
    open_file(DEMO.name, DEMO.read_bytes())


def open_trial(content: bytes) -> None:
    """Открывает файл со спрятанной схемой и запоминает прежний, чтобы к нему можно было вернуться."""
    before = st.session_state.get("before_trial") or st.session_state.get("file") or (DEMO.name, DEMO.read_bytes())
    open_file(TRIAL_FILE, content)
    st.session_state["before_trial"] = before


def before_trial() -> str | None:
    """Имя файла, с которым работали до испытания. None, если открыт обычный файл."""
    return st.session_state["before_trial"][0] if "before_trial" in st.session_state else None


def leave_trial() -> None:
    """Возвращает файл, который был открыт до испытания."""
    open_file(*st.session_state["before_trial"])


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


def keep_value(name: str, first: object) -> dict[str, object]:
    """То же для поля, ползунка или списка с несколькими ответами: сначала там стоит first."""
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
    """Ставит отметку или снимает её."""
    _change_mark(item, None if item in marks() else Mark(kind, score, reason, datetime.now().replace(microsecond=0)))


def set_outcome(item: str, outcome: str) -> None:
    """Записывает, чем кончилась проверка. Пустой итог значит, что она ещё идёт."""
    _change_mark(item, replace(marks()[item], outcome=outcome))


def outcomes() -> dict[str, str]:
    """Что уже проверено и чем это кончилось."""
    return {item: mark.outcome for item, mark in marks().items() if mark.outcome}


def _change_mark(item: str, mark: Mark | None) -> None:
    """Меняет список на диске. Если не вышло, изменение остаётся на экране и сохранится вместе со следующим."""
    unsaved = st.session_state.setdefault("unsaved", {})
    unsaved[item] = mark
    _, content = st.session_state["file"]
    try:
        st.session_state["marks"] = _mark_book(content, MARKS, rules_version()).change(unsaved)
        unsaved.clear()
        st.session_state.pop("marks_error", None)
    except MarksError as error:
        st.session_state["marks"] = apply(marks(), {item: mark})
        st.session_state["marks_error"] = str(error)


def marks_table(analysis: Analysis) -> pd.DataFrame:
    """Журнал отметок для показа и выгрузки. Номер дела технический, поэтому вместо него название и операции."""
    schemes, rows = {scheme.id: scheme for scheme in analysis.schemes}, []
    for item, mark in marks().items():
        scheme, kind = schemes.get(item), mark.kind.capitalize()
        name = f"{kind}: {scheme.name}" if scheme else f"{kind} {item}"
        transfers = [one.id for one in scheme.transfers] if scheme else [item] if item in analysis.transfers else []
        rows.append((item, name, mark.score, mark.outcome or IN_PROGRESS, mark.reason, ", ".join(transfers),
                     mark.time))
    return pd.DataFrame(rows, columns=["номер", "что", "оценка", "итог", "почему", "операции", "отмечено"])


def show_marks() -> None:
    """Выбирает список отметок, который откроет страница «Риски»."""
    st.session_state["risk_section"] = MARKED


def show_thresholds() -> None:
    """Выбирает ползунки порогов, которые откроет страница «Испытание»."""
    st.session_state["trial_part"] = THRESHOLDS


def show_case(case_id: str) -> None:
    """Выбирает дело, которое откроет страница «Граф»."""
    st.session_state["graph_mode"] = "Дело"
    st.session_state["case"] = case_id


def show_account(account: str) -> None:
    """Выбирает счёт, который откроет страница «Граф»."""
    st.session_state["graph_mode"] = "Счёт"
    st.session_state["account"] = account
