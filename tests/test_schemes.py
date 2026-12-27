"""Каждая схема на маленьком примере: сначала то, что надо найти, рядом честный двойник."""

from datetime import timedelta

import pytest
from conftest import NOON, Book

from trace_lite import Analysis, roles
from trace_lite.codes import (
    AMOUNT,
    CHAIN,
    COLLECTION,
    DAY_BURST,
    FAN_IN,
    NIGHT_BURST,
    RING,
    SPLIT_MERGE,
    STRUCTURING,
    TWO_CITIES,
)
from trace_lite.schemes.two_cities import distance_km


def after(**pause: float):
    """Момент через указанное время после полудня."""
    return NOON + timedelta(**pause)


def kinds(analysis: Analysis) -> set[str]:
    return {scheme.kind for scheme in analysis.schemes}


def scores(analysis: Analysis, items: list[str]) -> list[int]:
    return [analysis.transfers[item].score for item in items]


def test_calm_file_has_no_alarms(book):
    analysis = book.analyze()
    assert not analysis.schemes
    assert max(found.score for found in analysis.transfers.values()) < 40
    assert max(found.score for found in analysis.accounts.values()) < 40


# --- Цепочка посредников ------------------------------------------------------------------------


def chain(book: Book, pause: int, keep: float = 0.95) -> list[str]:
    """90 000 проходят через двух посредников."""
    route = ["P01", "M1", "M2", "END"]
    return [
        book.pay(after(minutes=pause * step), route[step], route[step + 1], round(90_000 * keep ** step))
        for step in range(3)
    ]


def test_chain_is_found_with_roles_and_reasons(book):
    items = chain(book, pause=20)
    analysis = book.analyze()
    scheme = next(scheme for scheme in analysis.schemes if scheme.kind == CHAIN)
    assert [item.id for item in scheme.transfers] == items
    assert scheme.roles == {"P01": roles.SOURCE, "M1": roles.MULE, "M2": roles.MULE, "END": roles.FINAL}
    assert min(scores(analysis, items)) >= 70
    assert "P01 → M1 → M2 → END" in scheme.story
    assert "отправил дальше 95%" in analysis.transfers[items[1]].reasons[0]
    assert analysis.accounts["M1"].score > analysis.accounts["P01"].score


def test_chain_is_followed_when_the_sum_becomes_small(book):
    """Крупной должна быть только первая сумма. Дальше она тает, но цепочка не рвётся."""
    items = [book.pay(after(minutes=15 * step), sender, receiver, amount) for step, (sender, receiver, amount) in
             enumerate([("P01", "M1", 52_000), ("M1", "M2", 49_000), ("M2", "M3", 46_000), ("M3", "END", 43_500)])]
    analysis = book.analyze()
    assert next(scheme for scheme in analysis.schemes if scheme.kind == CHAIN).transfer_ids == set(items)


def test_source_of_the_chain_is_not_accused(book):
    """Первым в цепочке часто стоит обманутый человек: высокий риск он за это не получает."""
    chain(book, pause=20)
    assert book.analyze().accounts["P01"].score < 70


@pytest.mark.parametrize(("pause", "keep"), [(180, 0.95), (20, 0.5)])
def test_slow_or_partial_transfer_is_not_a_chain(book, pause, keep):
    items = chain(book, pause, keep)
    analysis = book.analyze()
    assert CHAIN not in kinds(analysis)
    assert max(scores(analysis, items)) < 70


def test_spending_in_a_shop_is_not_a_chain(book):
    for day in range(12):
        book.pay(after(days=day - 11, hours=2), f"P{day:02}", "SHOP", 9_000)
    items = [book.pay(NOON, "P01", "P02", 60_000), book.pay(after(minutes=30), "P02", "SHOP", 58_000)]
    analysis = book.analyze()
    assert CHAIN not in kinds(analysis)
    assert max(scores(analysis, items)) < 70


def test_known_limit_rent_looks_like_a_chain(book):
    """Известная ошибка: родители прислали деньги, студент сразу заплатил за жильё."""
    items = [book.pay(NOON, "P01", "P02", 120_000), book.pay(after(minutes=40), "P02", "P03", 120_000)]
    assert min(scores(book.analyze(), items)) >= 70


# --- Свои признаки -----------------------------------------------------------------------------


def test_split_and_merged_sum(book):
    items = [
        book.pay(NOON, "P01", "HUB", 150_000),
        *[book.pay(after(minutes=8 + 5 * k), "HUB", f"M{k}", 47_000 + 1_000 * k) for k in range(3)],
        *[book.pay(after(minutes=30 + 5 * k), f"M{k}", "END", 45_500 + 1_000 * k) for k in range(3)],
    ]
    analysis = book.analyze()
    scheme = next(scheme for scheme in analysis.schemes if scheme.kind == SPLIT_MERGE)
    assert scheme.transfer_ids == set(items)
    assert scheme.roles["HUB"] == roles.SPLITTER
    assert scheme.roles["END"] == roles.COLLECTOR
    assert min(scores(analysis, items)) >= 70


def ring(book: Book, last: str) -> list[str]:
    """Сумма обходит три счёта с паузами по два часа и возвращается к last."""
    route = ["P01", "P05", "P09", last]
    return [
        book.pay(after(hours=2 * step), route[step], route[step + 1], 90_000 - 1_500 * step) for step in range(3)
    ]


def test_money_in_a_ring(book):
    items = ring(book, "P01")
    analysis = book.analyze()
    assert kinds(analysis) == {RING}
    assert min(scores(analysis, items)) >= 70
    assert "круг из 3" in analysis.transfers[items[0]].reasons[0]


def test_open_route_is_not_a_ring(book):
    items = ring(book, "P13")
    analysis = book.analyze()
    assert not kinds(analysis)
    assert max(scores(analysis, items)) < 70


def test_two_people_returning_a_debt_are_not_a_ring(book):
    book.pay(NOON, "P01", "P05", 90_000)
    book.pay(after(hours=5), "P05", "P01", 90_000)
    assert RING not in kinds(book.analyze())


def test_two_cities_need_a_second_sign(book):
    """Одной скорости мало для высокого риска, а вместе с необычной суммой хватает."""
    book.pay(NOON, "P01", "P05", 9_000, city="Актобе", channel="card")
    usual = book.pay(after(minutes=20), "P01", "P06", 9_500, city="Алматы", channel="card")
    book.pay(NOON, "P02", "P07", 9_000, city="Актобе", channel="card")
    big = book.pay(after(minutes=20), "P02", "P08", 32_000, city="Алматы", channel="card")
    analysis = book.analyze()
    assert kinds(analysis) == {TWO_CITIES}
    assert 40 <= analysis.transfers[usual].score < 70
    assert analysis.transfers[big].score >= 70
    assert "быстрее самолёта" in analysis.transfers[big].reasons[0]


def test_ordinary_trip_is_not_two_cities(book):
    book.pay(NOON, "P01", "P05", 9_000, city="Актобе")
    book.pay(after(hours=6), "P01", "P06", 9_000, city="Алматы")
    book.pay(NOON, "P02", "P05", 9_000, city="Караганда")
    book.pay(after(minutes=20), "P02", "P06", 9_000, city="Темиртау")
    assert TWO_CITIES not in kinds(book.analyze())


def test_distance():
    assert distance_km("Актобе", "Алматы") == pytest.approx(1690, abs=30)
    assert distance_km("Актобе", "Неизвестный") is None


# --- Сборы и серии -----------------------------------------------------------------------------


def collection(book: Book, *, is_equal: bool, share_out: float) -> list[str]:
    """Семь человек переводят одному. Часть собранного уходит дальше через два часа."""
    amounts = [10_000 if is_equal else 9_000 + 1_300 * k for k in range(7)]
    items = [book.pay(after(hours=2 * k), f"P{k:02}", "BOX", amount) for k, amount in enumerate(amounts)]
    if share_out:
        items.append(book.pay(after(hours=14), "BOX", "OUT", round(sum(amounts) * share_out)))
    return items


def test_collected_and_cashed_out(book):
    items = collection(book, is_equal=False, share_out=0.95)
    analysis = book.analyze()
    assert FAN_IN in kinds(analysis)
    assert min(scores(analysis, items)) >= 70
    assert analysis.roles["BOX"] == roles.COLLECTOR
    assert analysis.accounts["P00"].score < 70  # плательщики могли пострадать


def test_gift_collection_stays_calm(book):
    items = collection(book, is_equal=True, share_out=0)
    analysis = book.analyze()
    assert kinds(analysis) == {COLLECTION}
    assert max(scores(analysis, items)) < 40


def test_unclear_collection_gets_medium_risk(book):
    items = collection(book, is_equal=False, share_out=0.3)
    assert all(40 <= score < 70 for score in scores(book.analyze(), items[:-1]))


def test_series_below_the_limit(book):
    items = [book.pay(after(minutes=40 * k), "P01", "P05", amount) for k, amount in enumerate((49_800, 49_900, 49_700))]
    analysis = book.analyze()
    assert STRUCTURING in kinds(analysis)
    assert min(scores(analysis, items)) >= 70
    assert "чуть ниже 50 000" in analysis.transfers[items[0]].reasons[0].replace("\u00a0", " ")


def test_two_sums_or_lower_sums_are_not_a_series(book):
    items = [book.pay(after(minutes=40 * k), "P01", "P05", 49_800) for k in range(2)]
    items += [book.pay(after(minutes=40 * k), "P02", "P06", 45_000) for k in range(4)]
    analysis = book.analyze()
    assert STRUCTURING not in kinds(analysis)
    assert max(scores(analysis, items)) < 70


@pytest.mark.parametrize(("hour", "kind", "is_high"), [(3, NIGHT_BURST, True), (15, DAY_BURST, False)])
def test_series_at_night_weighs_more_than_by_day(book, hour, kind, is_high):
    start = NOON.replace(hour=hour)
    items = [book.pay(start + timedelta(minutes=6 * k), "P01", f"P{k + 5:02}", 11_000) for k in range(4)]
    analysis = book.analyze()
    assert kinds(analysis) == {kind}
    assert all((score >= 70) == is_high for score in scores(analysis, items))


# --- Необычная сумма и честные двойники --------------------------------------------------------


def test_unusual_amount_has_numbers_in_the_reason(book):
    item = book.pay(NOON, "P01", "P05", 200_000)
    analysis = book.analyze()
    assert kinds(analysis) == {AMOUNT}
    assert analysis.transfers[item].score >= 70
    assert "выше обычной для счёта: 200 000 ₸ против" in analysis.transfers[item].reasons[0].replace("\u00a0", " ")


def test_big_purchase_in_a_shop_stays_below_high_risk(book):
    for day in range(12):
        book.pay(after(days=day - 11, hours=2), f"P{day:02}", "SHOP", 9_000)
    item = book.pay(NOON, "P01", "SHOP", 900_000)
    assert book.analyze().transfers[item].score < 70


def test_salary_day_is_calm(book):
    items = [book.pay(after(minutes=2 * k), "FIRM", f"P{k:02}", 180_000 + 9_000 * k) for k in range(12)]
    analysis = book.analyze()
    assert max(scores(analysis, items)) == 0
    assert analysis.roles["FIRM"] == roles.EMPLOYER
    assert "зарплатную рассылку" in analysis.transfers[items[0]].reasons[0]
