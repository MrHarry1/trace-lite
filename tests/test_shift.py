"""Сдвиг порогов: обычные значения те же, что в настройках, а разница в списке показана целиком."""

import pytest
from conftest import DEMO

from trace_lite import load_transactions
from trace_lite.config import DEFAULT, HIGH
from trace_lite.shift import KNOBS, USUAL, settings, shift


@pytest.fixture(scope="module")
def table():
    return load_transactions(DEMO).transactions


def urgent(analysis) -> int:
    return sum(analysis.riskiest(scheme).level == HIGH for scheme in analysis.schemes)


def test_usual_values_are_the_ones_the_program_works_with():
    assert settings(USUAL) == DEFAULT
    assert all(knob.start in knob.values for knob in KNOBS.values())


@pytest.mark.parametrize("name", KNOBS)
def test_every_knob_changes_its_own_threshold(name):
    other = next(value for value in KNOBS[name].values if value != USUAL[name])
    assert settings({name: other}) != DEFAULT


def test_nothing_changes_until_a_threshold_is_moved(demo, table):
    found = shift(demo, table, {})
    assert not found.added
    assert not found.gone


def test_operations_that_left_the_list_are_shown(demo, table):
    """В обоих сборах демо-файла по 11 плательщиков: если ждать двенадцати, сборы пропадают из списка."""
    found = shift(demo, table, {"fan_in_senders": 12})
    assert len(found.gone) == 21
    assert not found.added
    assert all(found.shifted.transfers[item.id].score < 70 <= demo.transfers[item.id].score for item in found.gone)


def test_operations_that_joined_the_list_are_shown(demo, table):
    found = shift(demo, table, {"amount": 6})
    assert len(found.added) == 2
    assert not found.gone


def test_same_operations_may_fall_into_other_cases(demo, table):
    """Посредникам дали всего 15 минут: операции видны и по сумме, но цепочки распались на отдельные дела."""
    found = shift(demo, table, {"transit_minutes": 15})
    assert not found.added
    assert not found.gone
    assert urgent(found.shifted) > urgent(demo)
