"""Формула оценки и её главное правило: город, канал и возраст счёта сами по себе не дают высокий риск."""

import math
from random import Random

import pytest

from trace_lite.codes import AMOUNT, NIGHT, TWO_CITIES
from trace_lite.config import DEFAULT, HIGH, LOW, MEDIUM, level_of
from trace_lite.scoring import Signal, assess, combine

CITIES = ["Актобе", "Астана", "Алматы", "Шымкент", "Атырау", "Нет такого города"]


def signal(weight: float, *, is_supporting: bool = False, code: str = AMOUNT) -> Signal:
    return Signal(code, weight, f"вес {weight}", is_supporting)


@pytest.mark.parametrize(("score", "level"), [(0, LOW), (39, LOW), (40, MEDIUM), (69, MEDIUM), (70, HIGH), (100, HIGH)])
def test_levels_follow_the_task(score, level):
    assert level_of(score) == level


def test_formula():
    assert combine([]) == 0
    assert combine([signal(0.75)]) == 75
    assert combine([signal(0.75), signal(0.35), signal(0.10)]) == round(100 * (1 - 0.25 * 0.65 * 0.90))


def test_order_of_signals_does_not_matter():
    signals = [signal(weight) for weight in (0.8, 0.35, 0.15, 0.1)]
    assert combine(signals) == combine(signals[::-1])


def test_small_signals_alone_do_not_raise_an_alarm():
    """Ночь, новый получатель, сумма у порога и новый счёт вместе остаются ниже 70."""
    weights = DEFAULT.weights
    small = [weights.night, weights.new_recipient, weights.near_limit, weights.new_account, weights.amount[2]]
    assert combine(signal(weight) for weight in small) < 70


def test_context_alone_stays_below_high_risk():
    context = [signal(0.65, is_supporting=True), signal(0.4, is_supporting=True), signal(0.15, is_supporting=True)]
    assert combine(context) == 69
    assert combine([*context, signal(0.10), signal(0.10)]) == 69  # мелочи решать тоже не могут
    assert combine([*context, signal(0.20)]) >= 70  # а сумма вдвое выше обычной уже поведение


def test_contributions_add_up_to_the_score():
    found = assess([signal(0.75), signal(0.35), signal(0.10), signal(0.15)], "")
    assert sum(points for _, points in found.contributions()) == found.score
    capped = assess([signal(0.65, is_supporting=True), signal(0.4, is_supporting=True)], "")
    assert sum(points for _, points in capped.contributions()) == capped.score == 69


def test_every_score_has_one_to_three_reasons():
    assert assess([], "всё спокойно").reasons == ("всё спокойно",)
    assert len(assess([signal(0.1)] * 5, "").reasons) == 3


def test_fourth_reason_joins_the_third_line_and_nothing_is_lost():
    found = assess([signal(0.8), signal(0.5), signal(0.1), signal(0.15)], "")
    lines = found.explanation()
    assert [reason for _, reason, _ in lines] == list(found.reasons) == ["вес 0.8", "вес 0.5", "вес 0.1. вес 0.15"]
    assert sum(int(points) for points, _, _ in lines) == found.score == 92
    assert assess([], "всё спокойно").explanation() == [("0", "всё спокойно", "")]


@pytest.mark.parametrize("seed", range(5))
def test_city_channel_and_age_never_give_high_risk_alone(book, seed):
    """В спокойном файле город, канал и возраст счёта случайные: высокого риска быть не должно."""
    random = Random(seed)
    for row in book.rows:
        row |= {"city": random.choice(CITIES), "channel": random.choice(["card", "atm", "web", "mobile"]),
                "sender_account_age_days": float(random.choice([0, 1, 15, 700]))}
    for number in range(40):  # подряд в разных городах: признак «Два города» сработает много раз
        time = book.rows[number]["timestamp"]
        book.pay(time.replace(minute=59), book.rows[number]["sender_account"], f"S{number:02}", 9_000,
                 city=random.choice(CITIES), channel="card", age=1)
    analysis = book.analyze()
    codes = {found.code for item in analysis.transfers.values() for found in item.signals}
    assert TWO_CITIES in codes
    assert max(found.score for found in analysis.transfers.values()) < 70
    assert max(found.score for found in analysis.accounts.values()) < 70


def test_context_columns_do_not_create_alarms_in_demo(demo):
    """Каждая операция с высоким риском набирает его только вместе с признаком поведения."""
    for found in demo.transfers.values():
        if found.level == HIGH:
            assert any(not item.is_supporting for item in found.signals)


def test_weights_of_strong_features_are_enough_for_high_risk():
    weights = DEFAULT.weights
    strong = [*weights.chain, weights.split_merge, weights.ring, weights.fan_in, weights.structuring,
              weights.night_burst]
    assert all(combine([signal(weight)]) >= 70 for weight in strong)
    assert combine([signal(weights.night, code=NIGHT)]) < 40
    assert not math.isclose(weights.day_burst, weights.night_burst)
