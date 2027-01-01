"""Второе мнение: признаки посчитаны верно, деревья отвечают как при обучении, оценки от модели не зависят."""

from datetime import datetime, timedelta
from statistics import median

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import GradientBoostingClassifier

from research.train import as_text, examples
from trace_lite import analyze
from trace_lite.cities import CITIES, distance_km
from trace_lite.config import DEFAULT
from trace_lite.ledger import Ledger
from trace_lite.opinion import FASTEST, FEATURES, NEVER, model, read, table
from trace_lite.quality import compare_opinions, generate

HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def slow_row(ledger, item):
    """Те же признаки, посчитанные прямо по определению."""
    mine, got = ledger.outgoing[item.sender], ledger.incoming.get(item.sender, [])
    theirs, passed = ledger.incoming[item.receiver], ledger.outgoing.get(item.receiver, [])

    def near(items, window):
        return [other for other in items if abs(other.time - item.time) <= window]

    def after(window):
        return [other for other in passed if timedelta(0) <= other.time - item.time <= window]

    def minutes(items):
        waits = [abs(other.time - item.time) for other in items]
        return min(waits).total_seconds() / 60 if waits else NEVER

    rest = [other.amount for other in mine if other.id != item.id]
    limit = next((limit for limit in DEFAULT.thresholds.round_limits if limit > item.amount), None)
    before = [other for other in got if timedelta(0) <= item.time - other.time <= DAY]
    known = [other for other in mine if other.city in CITIES]
    speeds = [
        min(distance_km(a.city, b.city) / max((b.time - a.time).total_seconds() / 3600, 1 / 60), FASTEST)
        for a, b in zip(known, known[1:]) if item.id in (a.id, b.id)]
    dates = [other.time.date() for other in ledger.transfers]
    return (
        item.amount / (median(rest) if len(rest) >= 3 else ledger.median_amount), item.amount / ledger.median_amount,
        (limit - item.amount) / limit if limit else 1, item.time.hour + item.time.minute / 60,
        len(near(mine, HOUR)), len({other.receiver for other in near(mine, HOUR)}),
        sum(other.receiver == item.receiver for other in near(mine, DAY)), len(mine),
        sum(other.amount for other in before if item.time - other.time <= HOUR) / item.amount, minutes(before),
        len(near(theirs, HOUR)), len({other.sender for other in near(theirs, 2 * DAY)}),
        len({other.sender for other in theirs}), len({other.time.date() for other in theirs}), len(passed),
        sum(other.amount for other in after(HOUR)) / item.amount, minutes(after(DAY)),
        sum(other.amount for other in after(DAY)) / sum(other.amount for other in near(theirs, 2 * DAY)),
        max(speeds, default=0), (max(dates) - min(dates)).days + 1)


def test_fast_features_match_their_definitions(demo):
    """Быстрый расчёт идёт по отсортированным спискам, медленный по определению. Ответ один."""
    for ledger in (demo.ledger, Ledger(next(generate(3).cut(7)).transactions)):
        expected = np.array([slow_row(ledger, item) for item in ledger.transfers], dtype=float)
        np.testing.assert_allclose(table(ledger), expected, rtol=1e-9, atol=1e-6)
        assert expected.shape[1] == len(FEATURES)


def test_saved_trees_answer_like_the_library_that_trained_them():
    rows, answers = examples(generate(1))
    trained = GradientBoostingClassifier(n_estimators=12, max_depth=3, random_state=1).fit(rows, answers)
    ours = read(as_text(trained)).chances(rows)
    np.testing.assert_allclose(ours, trained.predict_proba(rows)[:, 1], atol=1e-5)


def test_model_almost_always_agrees_on_the_demo_file(demo):
    opinion = demo.opinion
    assert len(opinion.alarms) == 102
    assert len(opinion.doubts) <= 3
    assert len(opinion.extra) <= 3


def test_doubts_point_to_false_alarms_in_short_files():
    """За три дня не видно, что мастеру платят каждый день. Модель отличает его от сбора, правила нет."""
    checked = compare_opinions(months=(101, 102), days=3)
    assert checked.rules.share < 0.7
    assert checked.agreed.share > 0.9
    assert checked.doubted.share < 0.1


def test_opinion_changes_no_score(demo):
    before = {item: found.score for item, found in demo.transfers.items()}
    assert demo.opinion.chances.keys() == before.keys()
    assert {item: found.score for item, found in demo.transfers.items()} == before


def test_account_age_and_channel_are_invisible_to_the_model(demo):
    """Судить по возрасту счёта и каналу нельзя, поэтому модель их не получает."""
    changed = demo.transactions.assign(sender_account_age_days=1.0, channel="web")
    np.testing.assert_array_equal(table(Ledger(changed)), table(demo.ledger))


def test_usual_payment_in_another_city_is_not_suspected(book):
    """Скорость между городами сама по себе ничего не решает."""
    day = datetime(2026, 11, 12, 13, 0)
    first = book.pay(day, "P01", "P02", 9_000, city="Актобе")
    second = book.pay(day + timedelta(minutes=20), "P01", "P03", 9_500, city="Алматы")
    opinion = book.analyze().opinion
    assert not {first, second} & opinion.suspected


def test_file_with_one_operation_gets_an_opinion():
    one = generate(1).transactions.head(1)
    assert len(analyze(one).opinion.chances) == 1


@pytest.mark.parametrize(("item", "expected"), [("doubts", "сомневается"), ("agreed", "тоже считает"), ("calm", "")])
def test_words_for_each_answer(demo, item, expected):
    opinion = demo.opinion
    groups = {"doubts": opinion.doubts, "agreed": opinion.alarms & opinion.suspected,
              "calm": opinion.chances.keys() - opinion.alarms - opinion.suspected}
    answer = opinion.about(min(groups[item]))
    assert expected in answer if expected else answer == ""


def test_case_is_doubtful_only_when_every_alarm_in_it_is(demo):
    for scheme in demo.schemes:
        alarms = {item for item in scheme.transfer_ids if demo.transfers[item].score >= 70}
        assert demo.opinion.doubts_case(scheme) == (bool(alarms) and alarms <= demo.opinion.doubts)


def test_cut_month_keeps_every_operation_and_answer():
    month = generate(2)
    parts = list(month.cut(7))
    assert pd.concat([part.transactions for part in parts])["transaction_id"].tolist() == \
        month.transactions["transaction_id"].tolist()
    assert {item for part in parts for item in part.suspicious} == month.suspicious.keys()


def test_importance_covers_all_features():
    assert list(model().importance) == list(FEATURES)
    assert sum(model().importance.values()) == pytest.approx(1, abs=1e-3)
