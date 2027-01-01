"""Испытание: границы, которые обещает страница, совпадают с тем, что делает анализ."""

import pytest

from trace_lite import analyze
from trace_lite.codes import CHAIN, COLLECTION, FAN_IN, RING, SPLIT_MERGE, TWO_CITIES
from trace_lite.config import HIGH, MEDIUM
from trace_lite.honest import honest_stories
from trace_lite.loading import COLUMNS
from trace_lite.trial import plots, repeat, run

KINDS = (CHAIN, SPLIT_MERGE, RING, FAN_IN, TWO_CITIES)


def hidden(demo, kind: str, seed: int = 1, **changed: int):
    """Схема с обычными параметрами, в которой изменили только названные."""
    plot = plots(demo)[kind]
    return run(demo, plot, {**plot.start, **changed}, seed)


@pytest.mark.parametrize("kind", KINDS)
def test_everything_inside_the_borders_is_found_whole(demo, kind):
    for name, knob in plots(demo)[kind].knobs.items():
        inside = [value for value in knob.values if knob.fits(value)]
        for value in {inside[0], inside[-1]}:
            for seed in (1, 2):
                outcome = hidden(demo, kind, seed, **{name: value})
                assert outcome.is_whole, (name, value, seed)
                assert outcome.case.kind == kind


@pytest.mark.parametrize(("kind", "changed"), [
    (CHAIN, {"amount": 40_000}), (CHAIN, {"pause": 70}), (CHAIN, {"fee": 25}),
    (SPLIT_MERGE, {"amount": 40_000}), (SPLIT_MERGE, {"pause": 70}), (SPLIT_MERGE, {"fee": 25}),
])
def test_chain_outside_the_borders_is_not_whole(demo, kind, changed):
    assert not hidden(demo, kind, strangers=0, **changed).is_whole


@pytest.mark.parametrize(("kind", "changed"), [
    (RING, {"amount": 40_000}), (RING, {"size": 7}), (RING, {"pause": 30}), (RING, {"fee": 20}),
    (FAN_IN, {"payers": 4}), (TWO_CITIES, {"speed": 800}),
])
def test_other_schemes_outside_the_borders_are_not_seen(demo, kind, changed):
    outcome = hidden(demo, kind, **changed)
    assert outcome.case is None
    assert outcome.picture.transfers == outcome.hidden  # на графе показываем то, что спрятали


def test_late_cash_out_leaves_only_the_payments_in_the_case(demo):
    outcome = hidden(demo, FAN_IN, times=1, delay=30)
    assert outcome.caught == len(outcome.hidden) - 1
    assert outcome.case.kind == COLLECTION
    assert "за сутки после сбора крупных переводов дальше не было" in outcome.case.story


def test_two_cities_become_high_risk_only_with_an_unusual_amount(demo):
    assert hidden(demo, TWO_CITIES, ratio=1).found.level == MEDIUM
    assert hidden(demo, TWO_CITIES, ratio=5).found.level == HIGH


def test_large_sums_are_flagged_even_without_the_scheme(demo):
    outcome = hidden(demo, CHAIN, pause=120, strangers=0)
    assert outcome.case is None
    assert outcome.flagged == len(outcome.hidden) == 4


@pytest.mark.parametrize("kind", [CHAIN, SPLIT_MERGE])
def test_strangers_stay_out_of_the_case(demo, kind):
    plot = plots(demo)[kind]
    total = repeat(demo, plot, plot.start, tries=5)
    assert total.whole == total.tries == 5
    assert total.strangers >= 5 * 6
    assert total.false_alarms == 0


def test_the_file_itself_does_not_change(demo):
    before = demo.transactions.copy()
    outcome = hidden(demo, CHAIN)
    assert demo.transactions.equals(before)
    assert len(outcome.analysis.transfers) == len(before) + len(outcome.hidden) + len(outcome.strangers)


def test_numbers_of_operations_give_no_hints(demo):
    """Номера на X и Y видит человек. Если назвать операции как все остальные, оценки не изменятся."""
    checked = hidden(demo, CHAIN).analysis.transactions
    renamed = checked[list(COLUMNS)].assign(transaction_id=[f"T{number:06}" for number in range(len(checked))])
    assert analyze(renamed).transactions["risk_score"].tolist() == checked["risk_score"].tolist()


def test_same_seed_repeats_the_same_trial(demo):
    first, same, other = (hidden(demo, RING, seed).hidden for seed in (1, 1, 2))
    assert first == same
    assert {item.sender for item in first} != {item.sender for item in other}


def test_borders_are_written_with_units(demo):
    book = plots(demo)
    assert all(not plot.crossed(plot.start) for plot in book.values())
    assert book[CHAIN].crossed({**book[CHAIN].start, "pause": 90, "fee": 30}) == ["pause", "fee"]
    shown = [knob.border.replace("\u00a0", " ") for knob in book[CHAIN].knobs.values()]
    assert shown == ["от 50 000 ₸", "", "до 60 мин", "до 20%", ""]


# --- Честные истории ----------------------------------------------------------------------------


def test_honest_people_stay_below_high_risk_except_two_known_mistakes(demo):
    """Зарплата и перелёт спокойны. Аренду и машину система отличить не может, и мы об этом говорим."""
    for seed in range(1, 6):
        scores = {story.name: story.found.score for story in honest_stories(demo, seed)}
        assert scores["Зарплата"] == scores["Перелёт"] == 0
        assert {name for name, score in scores.items() if score >= 70} == {"Аренда", "Машина"}
