"""Каждая схема на маленьком примере: сначала то, что надо найти, рядом честный двойник."""

from datetime import timedelta

import pytest
from conftest import NOON, Book

from trace_lite import Analysis, roles
from trace_lite.advice import doubt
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


def test_ring_reasons_show_how_much_came_back(book):
    """Ушло 90 000, вернулось 87 000: объяснение не должно обещать, что вернулось всё."""
    items = ring(book, "P01")
    analysis = book.analyze()
    texts = [analysis.schemes[0].story, analysis.accounts["P05"].reasons[0]]
    texts += [analysis.transfers[item].reasons[0] for item in items]
    for content in (content.replace("\u00a0", " ") for content in texts):
        assert "90 000 ₸" in content
        assert "вернулось 87 000 ₸ (97%)" in content
        assert "90 000 ₸ вернулись" not in content


@pytest.mark.parametrize(("pause", "is_ring"), [(23, True), (25, False)])
def test_next_step_of_a_ring_comes_within_a_day(book, pause, is_ring):
    """Срок отсчитывается от шага к шагу, поэтому весь круг может занять несколько суток."""
    route = ["P01", "P05", "P09", "P13", "P01"]
    for step in range(4):
        book.pay(after(hours=pause * step), route[step], route[step + 1], 90_000 - 1_500 * step)
    assert (RING in kinds(book.analyze())) == is_ring


def test_open_route_is_not_a_ring(book):
    items = ring(book, "P13")
    analysis = book.analyze()
    assert kinds(analysis) <= {AMOUNT}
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


def test_collection_without_a_fast_cash_out_gets_medium_risk(book):
    items = collection(book, is_equal=False, share_out=0.3)
    analysis = book.analyze()
    assert all(40 <= score < 70 for score in scores(analysis, items[:-1]))
    assert "дальше ушло меньше половины" in found_collection(analysis).story


def test_partly_cashed_out_collection_says_how_much_is_gone(book):
    """Ушло 60%: вывод виден и входит в дело, но для высокого риска этого мало."""
    for day in range(4):  # такие суммы для счёта обычные, сами по себе они не подозрительны
        book.pay(after(days=day - 9), "BOX", "P09", 40_000)
    items = collection(book, is_equal=False, share_out=0.6)
    analysis = book.analyze()
    case = found_collection(analysis)
    assert case.kind == FAN_IN
    assert case.transfer_ids == set(items)
    assert "затем 60% суммы ушли дальше через 2 ч" in case.story.replace("\u00a0", " ")
    assert all(40 <= score < 70 for score in scores(analysis, items))
    assert max(analysis.accounts[name].score for name in ("BOX", "OUT")) < 70
    assert "меньше 70% собранного" in doubt(analysis, case)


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
    analysis = book.analyze()
    assert 40 <= analysis.transfers[item].score < 70
    assert "похож на магазин: ему платили 12 счетов" in analysis.schemes[0].story.replace("\xa0", " ")


def test_salary_day_is_calm(book):
    items = [book.pay(after(minutes=2 * k), "FIRM", f"P{k:02}", 180_000 + 9_000 * k) for k in range(12)]
    analysis = book.analyze()
    assert max(scores(analysis, items)) == 0
    assert analysis.roles["FIRM"] == roles.EMPLOYER
    assert "зарплатную рассылку" in analysis.transfers[items[0]].reasons[0]


# --- Вывод денег до конца сбора ----------------------------------------------------------------


def payments(book: Book) -> tuple[list[str], int]:
    """Семь человек платят раз в два часа: 9 000, 10 300 и так далее."""
    amounts = [9_000 + 1_300 * k for k in range(7)]
    return [book.pay(after(hours=2 * k), f"P{k:02}", "BOX", amount) for k, amount in enumerate(amounts)], sum(amounts)


def found_collection(analysis: Analysis):
    return next(scheme for scheme in analysis.schemes if scheme.kind in (FAN_IN, COLLECTION))


def test_money_leaves_before_the_last_payment(book):
    """Собрал, вывел, собрал ещё: вывод считается, а в объяснении сказано, что он был до конца сбора."""
    items, _ = payments(book)
    items += [book.pay(after(hours=7), "BOX", "OUT", 40_000), book.pay(after(hours=11), "BOX", "OUT", 32_000)]
    analysis = book.analyze()
    case = found_collection(analysis)
    assert case.kind == FAN_IN
    assert case.transfer_ids == set(items)
    assert min(scores(analysis, items)) >= 70
    assert "80% суммы ушли дальше ещё до конца сбора" in case.story
    assert "минуту" not in case.story


def test_money_leaves_in_several_steps(book):
    _, total = payments(book)
    book.pay(after(hours=7), "BOX", "OUT", 40_000)
    book.pay(after(hours=15), "BOX", "OUT", round(total * 0.95) - 40_000)
    story = found_collection(book.analyze()).story.replace("\u00a0", " ")
    assert "95% суммы ушли дальше: первый вывод ещё до конца сбора, последний через 3 ч после него" in story


def test_own_money_sent_during_a_collection_is_not_a_cash_out(book):
    """После первого взноса собрано 9 000, поэтому перевод на 80 000 не может быть выводом сбора."""
    items, _ = payments(book)
    book.pay(after(hours=1), "BOX", "OUT", 80_000)
    analysis = book.analyze()
    assert found_collection(analysis).kind == COLLECTION
    assert max(scores(analysis, items)) < 70


def test_salary_is_not_a_contribution(book):
    """Зарплата пришла во время сбора. Вместе с ней ушло бы меньше половины, но это не взнос."""
    items = collection(book, is_equal=False, share_out=0.95)
    for k in range(12):
        book.pay(after(hours=3, minutes=2 * k), "FIRM", "BOX" if k == 0 else f"P{k + 7:02}", 180_000 + 9_000 * k)
    case = found_collection(book.analyze())
    assert case.kind == FAN_IN
    assert case.transfer_ids == set(items)


def test_returned_contributions_are_not_a_cash_out(book):
    """Поездку отменили, и организатор вернул каждому его взнос."""
    items, _ = payments(book)
    returned = [book.pay(after(hours=14, minutes=20 * k), "BOX", f"P{k:02}", 9_000 + 1_300 * k) for k in range(7)]
    analysis = book.analyze()
    assert found_collection(analysis).kind == COLLECTION
    assert max(scores(analysis, [*items, *returned])) < 70


# --- Пересекающиеся дела -----------------------------------------------------------------------


def split_below_the_limit(book: Book) -> tuple[str, list[str]]:
    """Посредник получил 150 000 и отправил дальше тремя переводами чуть ниже 50 000."""
    income = book.pay(NOON, "P01", "HUB", 150_000)
    return income, [book.pay(after(minutes=10 + 10 * k), "HUB", f"A{k}", 49_900 - 100 * k) for k in range(3)]


def test_operation_from_two_cases_has_both_reasons(book):
    _, parts = split_below_the_limit(book)
    analysis = book.analyze()
    cases = {scheme.kind: scheme for scheme in analysis.schemes}
    assert cases.keys() == {CHAIN, STRUCTURING}
    assert cases[CHAIN].transfer_ids & cases[STRUCTURING].transfer_ids == set(parts)
    for item in parts:
        found = analysis.transfers[item]
        assert {CHAIN, STRUCTURING} <= {signal.code for signal in found.signals}
        assert found.reasons[0].startswith("Звено")
        assert found.reasons[1].startswith("Серия")
        assert sum(points for _, points in found.contributions()) == found.score <= 100


def test_second_case_raises_the_score_of_the_account(book):
    """Счёт замечен в двух делах: оценка выше, чем за каждое по отдельности, обе причины на виду."""
    split_below_the_limit(book)
    found = book.analyze().accounts["HUB"]
    alone = Book()
    alone.pay(NOON, "P01", "HUB", 150_000)
    alone.pay(after(minutes=10), "HUB", "A0", 149_000)
    assert found.score > alone.analyze().accounts["HUB"].score
    assert {signal.code for signal in found.signals} >= {CHAIN, STRUCTURING}


def test_chain_inside_a_collection_is_not_shown_twice(book):
    """Шестеро заплатили за полчаса, и деньги сразу ушли: это и сбор, и цепочка, но дело одно."""
    items = [book.pay(after(minutes=6 * k), f"P{k:02}", "BOX", 20_000 + 1_000 * k) for k in range(6)]
    items.append(book.pay(after(minutes=50), "BOX", "OUT", 128_000))
    analysis = book.analyze()
    assert [scheme.kind for scheme in analysis.schemes] == [FAN_IN]
    assert analysis.schemes[0].transfer_ids == set(items)
