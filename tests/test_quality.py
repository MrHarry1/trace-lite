"""Качество на своих размеченных данных не должно упасть незаметно."""

import pandas as pd
import pytest

from trace_lite.quality import generate, measure

MONTHS = range(1, 5)  # месяцы настройки; итоговые 101–120 считает страница «Метод»


def test_most_alarms_are_right_and_most_schemes_are_found():
    result = measure(MONTHS)
    assert result.precision >= 0.90
    assert result.recall >= 0.90


def test_honest_lookalikes_do_cause_mistakes():
    """Данные не подогнаны под систему: в них есть случаи, на которых она ошибается."""
    result = measure(MONTHS)
    assert result.wrong > 0
    assert result.found < result.suspicious


def test_same_seed_gives_same_month():
    pd.testing.assert_frame_equal(generate(7).transactions, generate(7).transactions)
    assert not generate(7).transactions.equals(generate(8).transactions)


def test_labels_point_to_real_operations():
    month = generate(3)
    known = set(month.transactions["transaction_id"])
    assert month.suspicious.keys() <= known
    assert month.tricky.keys() <= known
    assert not month.suspicious.keys() & month.tricky.keys()


def test_rare_fraud_makes_alarms_less_certain():
    """Система ошибается так же редко, но честных людей больше, поэтому доля верных тревог падает."""
    result = measure(MONTHS)
    same, rare, very_rare = (result.if_fraud_is(share) for share in (
        result.suspicious / result.operations, 0.01, 0.001))
    assert same[0] == pytest.approx(result.precision)
    assert same[1] == pytest.approx(1000 * (result.found + result.wrong) / result.operations)
    assert same[0] > rare[0] > very_rare[0]
    assert same[1] > rare[1] > very_rare[1]
