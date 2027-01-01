"""Формулировки: склонения, суммы и время."""

from datetime import datetime, timedelta

import pytest

from trace_lite import text


def plain(content: str) -> str:
    return content.replace(text.NBSP, " ")


@pytest.mark.parametrize(("number", "expected"), [
    (1, "1 перевод"), (2, "2 перевода"), (5, "5 переводов"), (11, "11 переводов"), (12, "12 переводов"),
    (21, "21 перевод"), (102, "102 перевода"), (111, "111 переводов"), (0, "0 переводов"),
    (5011, "5 011 переводов"),
])
def test_plural(number, expected):
    assert plain(text.plural(number, "перевод", "перевода", "переводов")) == expected


@pytest.mark.parametrize(("ratio", "expected"), [
    (2.4, "в 2,4 раза"), (8.0, "в 8 раз"), (3.0, "в 3 раза"), (9.96, "в 10 раз"), (12.7, "в 13 раз"),
    (22.1, "в 22 раза"), (113.2, "в 113 раз"), (1500, "в 1 500 раз"),
])
def test_times(ratio, expected):
    assert plain(text.times(ratio)) == expected


@pytest.mark.parametrize(("share", "expected"), [
    (0.102, "10%"), (0.014, "1,4%"), (0.02, "2%"), (1.0, "100%"), (0.0, "0%"), (0.0004, "0%"),
])
def test_percent(share, expected):
    assert text.percent(share) == expected


@pytest.mark.parametrize(("seconds", "expected"), [
    (10, "меньше минуты"), (25 * 60, "25 мин"), (78 * 60, "1 ч 18 мин"), (3600, "1 ч"), (51 * 3600, "2 дн 3 ч"),
])
def test_duration(seconds, expected):
    assert plain(text.duration(timedelta(seconds=seconds))) == expected


@pytest.mark.parametrize(("minutes", "expected"), [
    (0, "0 мин"), (6, "6 мин"), (60, "1 ч"), (636, "10 ч 36 мин"), (6000, "100 ч"),
])
def test_work_time_is_not_split_into_days(minutes, expected):
    assert plain(text.work_time(timedelta(minutes=minutes))) == expected


def test_money():
    assert plain(text.money(752_000)) == "752 000 ₸"
    assert plain(text.money_short(52_570_190)) == "52,6 млн ₸"
    assert [plain(text.amount(value)) for value in (752_000, 1_234.5, 0)] == ["752 000", "1 234,50", "0"]


def test_short_name():
    assert text.short_name("ACC0217") == "ACC0217"
    assert text.short_name("KZ750000000000012345") == "KZ750…12345"


def test_year_is_shown_only_when_it_changes():
    assert plain(text.period(datetime(2026, 11, 1), datetime(2026, 11, 30))) == "1 ноября – 30 ноября"
    assert plain(text.period(datetime(2026, 12, 15), datetime(2027, 1, 20))) == "15 декабря 2026 – 20 января 2027"
