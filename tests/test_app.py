"""Интерфейс: страницы открываются, битый файл не роняет приложение, а оценки те же, что в results.csv."""

import csv
import re
from datetime import datetime, timedelta

import pandas as pd
import pytest
from conftest import DEMO, NOON, ROOT, Book
from streamlit.testing.v1 import AppTest

PAGES = {
    "Риски": "ui/pages/risks.py", "Граф": "ui/pages/graph.py",
    "План": "ui/pages/plan.py", "Испытание": "ui/pages/trial.py", "Метод": "ui/pages/method.py",
}


@pytest.fixture(autouse=True)
def marks_folder(tmp_path, monkeypatch):
    """Отметки тестов не попадают в настоящую папку."""
    monkeypatch.setattr("ui.state.MARKS", tmp_path / "marks")
    return tmp_path / "marks"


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


def as_file(book: Book) -> bytes:
    return pd.DataFrame(book.rows).to_csv(index=False).encode()


def section(app: AppTest, name: str) -> AppTest:
    """Раздел страницы «Риски»."""
    app.switch_page(PAGES["Риски"]).run()
    app.segmented_control[0].set_value(name).run()
    assert not app.exception
    return app


@pytest.fixture
def opened() -> AppTest:
    """Приложение с открытым демо-файлом."""
    app = start()
    app.button(key="first_demo").click().run()
    assert not app.exception
    return app


def test_example_on_the_first_screen_is_a_real_row():
    with DEMO.open(encoding="utf-8", newline="") as file:
        row = next(row for row in csv.DictReader(file) if row["transaction_id"] == "T000433")
    shown = start().table[0].value["Пример"]
    assert shown.to_dict() == row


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


@pytest.mark.parametrize("name", ["Дела", "Уточнить", "Операции", "Счета", "Отмеченные"])
def test_risk_sections_open(opened, name):
    assert "Проверить стоит 102 операции из 1 000" in words(section(opened, name))


def test_every_case_is_in_one_of_two_lists(opened, demo):
    """Дела с высоким риском стоят в очереди, остальные собраны отдельно и тоже на виду."""
    shown = words(section(opened, "Дела"))
    assert "Они складываются в 27 дел" in shown
    assert f"Ещё {len(demo.schemes) - 27} дел с оценкой ниже 70: раздел «Уточнить»" in shown
    assert "Почему не высокий риск" not in shown
    shown = words(section(opened, "Уточнить"))
    assert shown.count("Почему не высокий риск") == shown.count("Что проверить") == len(demo.schemes) - 27


def test_two_cities_with_a_usual_amount_are_easy_to_see():
    """Оценка остаётся средней, но дело видно сразу, вместе с причиной и следующим шагом."""
    book = Book()
    book.pay(NOON, "P01", "SHOP1", 10_000, channel="card")
    far = book.pay(NOON + timedelta(minutes=30), "P01", "SHOP2", 10_000, channel="card", city="Алматы")
    assert 40 <= book.analyze().transfers[far].score < 70
    app = upload(start(), "обычные суммы.csv", as_file(book))
    assert "раздел «Уточнить»" in words(section(app, "Дела"))
    shown = words(section(app, "Уточнить"))
    for part in ("Два города", "город не может быть единственной причиной", "Уточнить у владельца"):
        assert part in shown


def test_operation_opens_every_case_it_belongs_to():
    """Перевод посредника входит и в цепочку, и в серию ниже порога: показываем оба дела."""
    book = Book()
    book.pay(NOON, "P01", "HUB", 150_000)
    for k in range(3):
        book.pay(NOON + timedelta(minutes=10 + 10 * k), "HUB", f"A{k}", 49_900)
    app = section(upload(start(), "два дела.csv", as_file(book)), "Операции")
    buttons = [button.label for button in app.button if button.label.startswith("Открыть дело")]
    assert buttons == ["Открыть дело «Цепочка посредников»", "Открыть дело «Серия ниже порога»"]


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
    assert section(opened, "Отмеченные").dataframe[0].value["номер"].tolist() == ["ring-T000367"]


def test_marks_are_there_after_a_restart(opened):
    """Отметили дело, операцию и счёт, закрыли программу, открыли тот же файл под другим именем."""
    for name, mark in (("Дела", "mark_chain-T000433"), ("Операции", None), ("Счета", None)):
        section(opened, name)
        button = opened.button(key=mark) if mark else next(
            button for button in opened.button if button.label == "Отметить для проверки")
        button.click().run()
    table = section(opened, "Отмеченные").dataframe[0].value
    assert table["что"].tolist() == ["Дело: Цепочка посредников", "Операция T000433", "Счёт ACC0188"]
    assert table["операции"].tolist() == ["T000433, T000435, T000437, T000438", "T000433", ""]
    marked = table["номер"].tolist()

    again = upload(start(), "копия.csv", DEMO.read_bytes())
    next(button for button in again.button if button.label == "Продолжить с отметок: 3").click().run()
    assert again.dataframe[0].value["номер"].tolist() == marked
    again.button(key="mark_chain-T000433").click().run()
    assert again.dataframe[0].value["номер"].tolist() == marked[1:]


def test_damaged_marks_do_not_stop_the_work(opened, marks_folder):
    section(opened, "Дела").button(key="mark_chain-T000433").click().run()
    saved, = marks_folder.iterdir()
    saved.write_text("{", encoding="utf-8")
    again = upload(start(), "transactions.csv", DEMO.read_bytes())
    assert "Файл с отметками испорчен" in again.warning[0].value
    section(again, "Дела").button(key="mark_ring-T000367").click().run()
    assert section(again, "Отмеченные").dataframe[0].value["номер"].tolist() == ["ring-T000367"]
    assert saved.read_text(encoding="utf-8") == "{"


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
    assert "Время 8 ч 26 мин" in words(opened)
    assert "Деньги 47 300 ₸" in words(opened)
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
        for name in ("Дела", "Уточнить", "Операции", "Счета", "Отмеченные"):
            section(app, name)


def test_calm_file_says_there_is_nothing_urgent():
    app = upload(start(), "спокойный.csv", as_file(Book()))
    app.switch_page(PAGES["Риски"]).run()
    assert app.title[0].value == "Операций с высоким риском нет"


def test_choice_survives_moving_between_pages(opened):
    opened.switch_page(PAGES["Граф"]).run()
    opened.selectbox[0].select("ring-T000367").run()
    opened.switch_page(PAGES["Метод"]).run()
    opened.switch_page(PAGES["Граф"]).run()
    assert opened.selectbox[0].value == "ring-T000367"


# --- Испытание ----------------------------------------------------------------------------------


@pytest.fixture
def trial() -> AppTest:
    """Страница «Испытание». Открывать файл для неё не нужно."""
    app = start().switch_page(PAGES["Испытание"]).run()
    assert not app.exception
    return app


def test_hidden_scheme_is_found_on_the_page(trial):
    shown = words(trial)
    assert "Схема найдена целиком: 4 операции из 4" in shown
    assert "Посторонних переводов рядом: 6, в дело попало: 0" in shown


def test_page_explains_which_border_is_crossed(trial):
    trial.select_slider(key="trial_chain_pause_widget").set_value(90).run()
    shown = words(trial)
    assert "Схему система не видит" in shown
    assert "Пауза у посредника: 90 мин, а система ищет до 60 мин" in shown
    assert "4 операции из 4 всё равно в списке на проверку" in shown
    assert not [button for button in trial.button if button.label == "Открыть на графе"]


def test_dots_under_the_slider_show_the_border(trial):
    dots = next(str(part.value) for part in trial.html if "60\u00a0мин: " in str(part.value))
    looks = re.findall(r'class="(\w+)" style="[^"]+" title="(\d+)', dots)
    assert [look for look, _ in looks] == ["whole"] * 8 + ["missed"] * 4
    assert looks[7][1] == "60"


def test_hidden_scheme_opens_on_the_graph(trial):
    next(button for button in trial.button if button.label == "Открыть на графе").click().run()
    assert not trial.exception
    assert trial.title[0].value == "Путь денег"
    assert "400 000 ₸ прошли через 3 посредников" in words(trial)
    trial.switch_page(PAGES["Риски"]).run()
    assert "Они складываются в 28 дел" in words(trial)


def test_page_shows_honest_people_too(trial):
    assert "В список на проверку попали 2" in words(trial)
    table = trial.dataframe[1].value
    assert len(table) == 7
    assert set(table.loc[table["Риск"] >= 70, "История"]) == {"Аренда", "Машина"}
