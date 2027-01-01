"""Отметки переживают перезапуск и не теряются, даже если с файлом что-то не так."""

import json
from dataclasses import replace
from datetime import datetime

import pytest
from conftest import DEMO

from trace_lite import load_transactions
from trace_lite.marks import CONFIRMED, Mark, MarkBook, MarksError

MARK = Mark("операция", 97, "Начало цепочки: 752 000\u00a0₸", datetime(2027, 1, 1, 13, 44))


@pytest.fixture(scope="module")
def table():
    return load_transactions(DEMO).transactions


def test_marks_come_back_after_restart(tmp_path, table):
    MarkBook(tmp_path, table).change({"T000433": MARK})
    assert MarkBook(tmp_path, table).load() == {"T000433": MARK}


def test_mark_can_be_removed(tmp_path, table):
    book = MarkBook(tmp_path, table)
    book.change({"T000433": MARK})
    book.change({"ACC0214": replace(MARK, kind="счёт")})
    assert book.change({"T000433": None}).keys() == {"ACC0214"}
    assert book.load().keys() == {"ACC0214"}


def test_outcome_of_the_check_is_kept_too(tmp_path, table):
    checked = replace(MARK, outcome=CONFIRMED)
    MarkBook(tmp_path, table).change({"T000433": MARK})
    MarkBook(tmp_path, table).change({"T000433": checked})
    assert MarkBook(tmp_path, table).load() == {"T000433": checked}


def test_marks_of_the_previous_version_are_still_read(tmp_path, table):
    """Раньше у отметки не было итога: такая проверка ещё не закончена."""
    book = MarkBook(tmp_path, table)
    book.change({"T000433": MARK})
    old = json.loads(book.path.read_text(encoding="utf-8"))
    del old["T000433"]["outcome"]
    book.path.write_text(json.dumps(old), encoding="utf-8")
    assert book.load() == {"T000433": MARK}


def test_several_changes_are_saved_at_once(tmp_path, table):
    book = MarkBook(tmp_path, table)
    book.change({"T000433": MARK})
    assert book.change({"T000433": None, "T000434": MARK, "T000435": MARK}).keys() == {"T000434", "T000435"}


def test_same_operations_keep_their_marks(tmp_path, table):
    """Файл переименовали, пересохранили в Excel или отсортировали: операции те же, отметки на месте."""
    MarkBook(tmp_path, table).change({"T000433": MARK})
    excel = "\r\n".join(DEMO.read_text(encoding="utf-8").replace(",", ";").splitlines()).encode("cp1251")
    for other in (load_transactions(excel).transactions, table.iloc[::-1]):
        assert MarkBook(tmp_path, other).load().keys() == {"T000433"}


def test_other_operations_have_their_own_marks(tmp_path, table):
    MarkBook(tmp_path, table).change({"T000433": MARK})
    assert MarkBook(tmp_path, table.iloc[:-1]).load() == {}


def test_marks_from_two_tabs_are_both_kept(tmp_path, table):
    first, second = MarkBook(tmp_path, table), MarkBook(tmp_path, table)
    first.change({"T000433": MARK})
    assert second.change({"T000434": MARK}).keys() == {"T000433", "T000434"}


@pytest.mark.parametrize("content", [
    "", "{", "[]", '{"T1": {"kind": "операция"}}', '{"T1": 5}',
    '{"T1": {"kind": "счёт", "score": 90, "reason": "", "time": "вчера"}}',
])
def test_damaged_file_gives_a_reason_and_is_not_overwritten(tmp_path, table, content):
    book = MarkBook(tmp_path, table)
    book.path.write_text(content, encoding="utf-8")
    for attempt in (book.load, lambda: book.change({"T000433": MARK})):
        with pytest.raises(MarksError, match="испорчен"):
            attempt()
    assert book.path.read_text(encoding="utf-8") == content


def test_folder_that_cannot_be_used_gives_a_reason(tmp_path, table):
    occupied = tmp_path / "marks"
    occupied.write_text("здесь уже лежит файл", encoding="utf-8")
    with pytest.raises(MarksError, match="Не удалось"):
        MarkBook(occupied, table).change({"T000433": MARK})
