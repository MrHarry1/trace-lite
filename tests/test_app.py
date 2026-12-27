"""Интерфейс: страницы открываются, битый файл не роняет приложение, а оценки те же, что в results.csv."""

import re
from datetime import datetime, timedelta

import pandas as pd
import pytest
from conftest import DEMO, ROOT, Book
from streamlit.testing.v1 import AppTest

PAGES = {
    "Риски": "ui/pages/risks.py", "Граф": "ui/pages/graph.py",
    "План": "ui/pages/plan.py", "Метод": "ui/pages/method.py",
}


def start() -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not app.exception
    return app


def upload(app: AppTest, name: str, content: bytes) -> AppTest:
    app.file_uploader[0].set_value((name, content, "text/csv")).run()
    assert not app.exception
    return app


def words(app: AppTest) -> str:
    """Весь текст страницы: заголовки, пояснения и подписи кнопок."""
    parts = [*app.title, *app.subheader, *app.error, *app.info, *app.warning, *app.html]
    shown = " ".join(re.sub(r"<style>.*?</style>|<[^>]+>", " ", str(part.value), flags=re.DOTALL) for part in parts)
    return " ".join(" ".join([shown, *(button.label for button in app.button)]).split())


def title(app: AppTest) -> str:
    return app.title[0].value.replace("\u00a0", " ")


@pytest.fixture
def opened() -> AppTest:
    """Приложение с открытым демо-файлом."""
    app = start()
    app.button(key="first_demo").click().run()
    assert not app.exception
    return app


def test_demo_file_shows_the_main_numbers(opened):
    shown = words(opened)
    for number in ("1 000", "205", "52 570 190 ₸", "1 ноября – 30 ноября"):
        assert number in shown


def test_uploaded_file_gives_the_same_result():
    app = upload(start(), "transactions.csv", DEMO.read_bytes())
    assert "102 операции с оценкой 70 и выше" in words(app)


@pytest.mark.parametrize(("content", "message"), [
    (b"", "Файл пустой"), (b"PK\x03\x04binary", "файл Excel"), (b"a;b\n1;2\n", "Не хватает колонок"),
])
def test_broken_file_shows_a_reason_and_the_app_keeps_working(content, message):
    app = upload(start(), "битый.csv", content)
    assert message in app.error[0].value
    assert app.file_uploader[0].value is None  # поле снова пустое, кнопка «Выбрать файл» на месте
    upload(app, "transactions.csv", DEMO.read_bytes())
    assert not app.error
    assert "transactions.csv" in app.title[0].value


def test_rows_with_mistakes_are_listed():
    lines = DEMO.read_text(encoding="utf-8").splitlines()[:40]
    lines[3] = lines[3].replace(",2026-", ",дата-", 1)
    app = upload(start(), "демо.csv", "\n".join(lines).encode())
    assert "1 строка пропущена" in words(app)


def test_pages_ask_for_a_file_first():
    app = start()
    for page in ("Риски", "Граф", "План"):
        app.switch_page(PAGES[page]).run()
        assert not app.exception
        assert app.title[0].value == "Сначала откройте файл"


@pytest.mark.parametrize("section", ["Дела", "Операции", "Счета", "Отмеченные"])
def test_risk_sections_open(opened, section):
    opened.switch_page(PAGES["Риски"]).run()
    opened.segmented_control[0].set_value(section).run()
    assert not opened.exception
    assert "Проверить стоит 102 операции из 1 000" in words(opened)


def test_scores_in_the_table_equal_results_csv(opened):
    opened.switch_page(PAGES["Риски"]).run()
    opened.segmented_control[0].set_value("Операции").run()
    shown = opened.dataframe[0].value
    saved = pd.read_csv(ROOT / "results.csv", index_col="transaction_id")["risk_score"]
    assert len(shown) == 1000
    assert shown.set_index("transaction_id")["risk_score"].sort_index().equals(saved.sort_index())


@pytest.mark.parametrize("mode", ["Дело", "Счёт", "Вся сеть"])
def test_graph_modes_open(opened, mode):
    opened.switch_page(PAGES["Граф"]).run()
    opened.segmented_control[0].set_value(mode).run()
    assert not opened.exception
    assert "Нажмите на узел" in words(opened)


def test_phone_gets_its_own_graph(opened, monkeypatch):
    """На телефоне цепочка идёт сверху вниз, остальные рисунки листают вбок, а счёт открывают кнопкой."""
    monkeypatch.setattr("ui.state.is_phone", lambda: True)
    opened.switch_page(PAGES["Граф"]).run()
    assert "Рисунок шире экрана" not in words(opened)
    opened.selectbox[0].select("ring-T000367").run()
    assert "Рисунок шире экрана" in words(opened)
    opened.pills[0].set_value("ACC0066").run()
    assert not opened.exception
    assert opened.selectbox[0].value == "ACC0066"


def test_from_risk_list_to_the_case_and_its_mark(opened):
    opened.switch_page(PAGES["Граф"]).run()
    opened.selectbox[0].select("ring-T000367").run()
    opened.button(key="mark_ring-T000367").click().run()
    assert opened.button(key="mark_ring-T000367").label == "Снять отметку"
    opened.switch_page(PAGES["Риски"]).run()
    opened.segmented_control[0].set_value("Отмеченные").run()
    assert opened.dataframe[0].value["номер"].tolist() == ["ring-T000367"]


def test_plan_changes_with_its_settings(opened):
    opened.switch_page(PAGES["План"]).run()
    hours, _, _ = opened.number_input
    order, border = opened.segmented_control
    assert title(opened) == "За 8 часов вы проверите 13 из 27 дел"
    assert "Совет: выберите порядок «По отдаче»" in words(opened)
    order.set_value("По отдаче").run()
    assert title(opened) == "За 8 часов вы проверите 20 из 27 дел"
    border.set_value(90).run()
    assert title(opened) == "За 8 часов вы успеете проверить всё"
    hours.set_value(1).run()
    assert title(opened) == "За 1 час вы проверите 2 из 11 дел"


def test_plan_counts_the_effect(opened):
    opened.switch_page(PAGES["План"]).run()
    assert "Время 8 ч 28 мин" in words(opened)
    assert "Деньги 47 400 ₸" in words(opened)
    *_, cost = opened.number_input
    cost.set_value(0).run()
    assert "Деньги 0 ₸" in words(opened)


def test_assistant_answer_is_marked_as_a_draft(opened):
    opened.switch_page(PAGES["Граф"]).run()
    opened.segmented_control[0].set_value("Счёт").run()
    next(button for button in opened.button if button.label == "Объясни этот счёт").click().run()
    assert "Черновик для аналитика" in words(opened)


def test_method_page_shows_quality_and_limits(opened):
    opened.switch_page(PAGES["Метод"]).run()
    assert not opened.exception
    for part in ("Где система ошибается", "Чего система не делает", "Из 100 тревог верны"):
        assert part in words(opened)


def test_pages_never_accuse_or_block(opened):
    """Этика: нет слов «виновен» и кнопок «заблокировать», на каждой странице есть пояснение."""
    for page in PAGES.values():
        opened.switch_page(page).run()
        shown = words(opened)
        assert "Подсказка для аналитика, не автоматическое обвинение" in shown
        labels = " ".join(button.label for button in opened.button).lower()
        assert not re.search("блокир|винов|заморо", labels)


def test_calm_and_tiny_files_open_everywhere():
    """В файле может не быть ни одной схемы или всего одна операция."""
    book = Book()
    tiny = pd.DataFrame(book.rows[:1])
    book.pay(datetime(2026, 11, 12) + timedelta(hours=15), "P01", "P02", 9_000)
    for table in (pd.DataFrame(book.rows), tiny):
        app = upload(start(), "спокойный.csv", table.to_csv(index=False).encode())
        for page in PAGES.values():
            app.switch_page(page).run()
            assert not app.exception
        app.switch_page(PAGES["Граф"]).run()
        for mode in ("Дело", "Счёт", "Вся сеть"):
            app.segmented_control[0].set_value(mode).run()
            assert not app.exception
        app.switch_page(PAGES["Риски"]).run()
        for section in ("Дела", "Операции", "Счета"):
            app.segmented_control[0].set_value(section).run()
            assert not app.exception


def test_calm_file_says_there_is_nothing_urgent():
    app = upload(start(), "спокойный.csv", pd.DataFrame(Book().rows).to_csv(index=False).encode())
    app.switch_page(PAGES["Риски"]).run()
    assert app.title[0].value == "Операций с высоким риском нет"


def test_choice_survives_moving_between_pages(opened):
    opened.switch_page(PAGES["Граф"]).run()
    opened.selectbox[0].select("ring-T000367").run()
    opened.switch_page(PAGES["Метод"]).run()
    opened.switch_page(PAGES["Граф"]).run()
    assert opened.selectbox[0].value == "ring-T000367"
