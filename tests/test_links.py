"""У посредника в тот же час бывают посторонние переводы: цепочка не рвётся, а чужое в неё не попадает."""

from datetime import timedelta

import pytest
from conftest import NOON, Book

from trace_lite import Analysis
from trace_lite.codes import CHAIN, SPLIT_MERGE
from trace_lite.config import DEFAULT
from trace_lite.ledger import Ledger
from trace_lite.profiles import build_profiles
from trace_lite.quality import generate
from trace_lite.quality.synthetic import STRANGER
from trace_lite.schemes.links import closest_parts, find_links


def pay(book: Book, minute: int, sender: str, receiver: str, amount: float) -> str:
    return book.pay(NOON + timedelta(minutes=minute), sender, receiver, amount)


def flows(analysis: Analysis, kind: str = CHAIN) -> list[set[str]]:
    """Операции каждой найденной цепочки."""
    return [scheme.transfer_ids for scheme in analysis.schemes if scheme.kind == kind]


def test_strangers_on_every_step_stay_outside(book):
    chain = [
        pay(book, 0, "P01", "M1", 300_000), pay(book, 20, "M1", "M2", 285_000),
        pay(book, 45, "M2", "M3", 272_000), pay(book, 60, "M3", "END", 260_000),
    ]
    strangers = [
        pay(book, 8, "P07", "M1", 15_000), pay(book, 12, "M1", "P08", 9_000), pay(book, 30, "P09", "M2", 20_000),
        pay(book, 35, "M2", "P10", 6_000), pay(book, 50, "P11", "M3", 8_000),
    ]
    analysis = book.analyze()
    assert flows(analysis) == [set(chain)]
    assert min(analysis.transfers[item].score for item in chain) >= 70
    assert max(analysis.transfers[item].score for item in strangers) < 40


def test_split_sum_is_found_next_to_an_unrelated_payment(book):
    """150 000 раздали тремя частями, а между ними ушли 12 000 другу. Вместе со всеми сумма больше поступления."""
    split = [
        pay(book, 0, "P01", "HUB", 150_000), pay(book, 8, "HUB", "A1", 50_000), pay(book, 12, "HUB", "A2", 48_000),
        pay(book, 16, "HUB", "A3", 46_000),
    ]
    friend = pay(book, 14, "HUB", "P07", 12_000)
    analysis = book.analyze()
    assert flows(analysis) == [set(split)]
    assert min(analysis.transfers[item].score for item in split) >= 70
    assert CHAIN not in {signal.code for signal in analysis.transfers[friend].signals}


def test_parts_that_meet_again_beat_a_closer_sum(book):
    """С чужими 52 000 сумма ближе к поступлению, но снова сошлись на одном счёте другие три части."""
    split = [
        pay(book, 0, "P01", "HUB", 150_000), pay(book, 8, "HUB", "A1", 50_000), pay(book, 12, "HUB", "A2", 46_000),
        pay(book, 16, "HUB", "A3", 44_000), pay(book, 30, "A1", "END", 48_000), pay(book, 34, "A2", "END", 44_500),
        pay(book, 38, "A3", "END", 42_500),
    ]
    pay(book, 14, "HUB", "P07", 52_000)
    assert flows(book.analyze(), SPLIT_MERGE) == [set(split)]


def test_gathered_sum_is_found_next_to_an_unrelated_receipt(book):
    gathered = [
        pay(book, 0, "A1", "M1", 100_000), pay(book, 5, "A2", "M1", 90_000), pay(book, 25, "M1", "END", 181_000),
    ]
    friend = pay(book, 12, "P07", "M1", 30_000)
    analysis = book.analyze()
    assert flows(analysis) == [set(gathered)]
    assert CHAIN not in {signal.code for signal in analysis.transfers[friend].signals}
    reason = analysis.accounts["M1"].reasons[0].replace("\u00a0", " ")
    assert "Получил 190 000 ₸ (2 перевода)" in reason


def test_two_sums_through_one_intermediary_are_not_mixed(book):
    first = [pay(book, 0, "P01", "M1", 100_000), pay(book, 30, "M1", "E2", 96_000)]
    second = [pay(book, 5, "P02", "M1", 95_000), pay(book, 20, "M1", "E1", 91_000)]
    found = flows(book.analyze())
    assert len(found) == 2
    assert set(first) in found
    assert set(second) in found


def test_closest_sum_goes_on_and_not_the_first_one(book):
    chain = [pay(book, 0, "P01", "M1", 100_000), pay(book, 25, "M1", "M2", 95_000), pay(book, 45, "M2", "END", 91_000)]
    pay(book, 5, "M1", "P07", 82_000)
    assert flows(book.analyze()) == [set(chain)]


def test_many_strangers_leave_only_a_guess(book):
    """Получил крупную сумму и раздал её многим: части подходят по сумме, но это может быть и совпадение."""
    for person in range(40):  # в этом файле обычный перевод 40 000, поэтому суммы ниже сами тревогу не дают
        for day in range(1, 5):
            time = NOON + timedelta(days=-day, minutes=7 * person)
            book.pay(time, f"R{person:02}", f"R{(person + day) % 40:02}", 40_000)
    pay(book, 0, "R01", "R20", 240_000)
    for k, amount in enumerate((90_000, 85_000, 80_000, 70_000)):
        pay(book, 5 + 16 * k, "R20", f"R{22 + 2 * k}", amount)
    analysis = book.analyze()
    case = next(scheme for scheme in analysis.schemes if scheme.kind == CHAIN)
    assert [item.amount for item in case.transfers] == [240_000, 90_000, 80_000, 70_000]
    assert "предположительный" in case.story
    assert all(40 <= analysis.transfers[item.id].score < 70 for item in case.transfers)
    assert 40 <= analysis.accounts["R20"].score < 70


def test_same_second_is_ordered_by_operation_number(book):
    """Деньги пришли и ушли в одну секунду, или в файле вовсе нет секунд: порядок задают номера."""
    items = {pay(book, 0, "P01", "M1", 90_000), pay(book, 0, "M1", "M2", 88_000), pay(book, 0, "M2", "END", 86_000)}
    assert flows(book.analyze()) == [items]


def test_chain_is_found_in_a_short_file_of_large_sums():
    """В файле только цепочка. Медиана сама велика, и крупной считается сумма от 100 000 ₸."""
    rows = Book()
    rows.rows.clear()
    items = {pay(rows, 25 * step, sender, receiver, amount) for step, (sender, receiver, amount) in enumerate((
        ("A", "B", 500_000), ("B", "C", 480_000), ("C", "D", 465_000), ("D", "E", 450_000)))}
    analysis = rows.analyze()
    assert flows(analysis) == [items]
    assert min(found.score for found in analysis.transfers.values()) >= 70


def test_choice_does_not_depend_on_names(book):
    """Одинаковые части и одинаковые сборщики: выбор решает время, а не номер счёта."""
    def build(ends: tuple[str, str]) -> list[set[str]]:
        other = Book()
        pay(other, 0, "P01", "HUB", 150_000)
        for k, end in enumerate((*ends, *ends)):
            pay(other, 5 + k, "HUB", f"A{k}", 70_000)
            pay(other, 20 + k, f"A{k}", end, 68_000)
        return flows(other.analyze(), SPLIT_MERGE)
    assert build(("X1", "X2")) == build(("X2", "X1"))


@pytest.mark.parametrize(("amounts", "low", "high", "goal", "expected"), [
    ((50, 45, 9), 80, 100, 100, {50, 45}),  # вместе больше поступления: лишний перевод отброшен
    ((34, 33, 30), 80, 100, 100, {34, 33, 30}),
    ((30, 31, 29, 45), 86, 107.5, 86, {30, 31, 29}),
    ((70, 5), 80, 100, 100, set()),  # не хватает
    ((90,), 80, 100, 100, set()),  # один перевод частями не считается
])
def test_closest_parts(amounts, low, high, goal, expected):
    book = Book()
    items = [pay(book, k, "P01", "P02", amount) for k, amount in enumerate(amounts)]
    ledger = Ledger(book.analyze().transactions)
    found = closest_parts([ledger.by_id[item] for item in items], low, high, goal)
    assert {item.amount for item in found} == expected


def test_strangers_do_not_hide_schemes_in_a_crowded_month():
    """На месяцах, где посторонние есть у каждого посредника, находим почти всё и почти не берём чужого."""
    found = real = wrong = strangers = 0
    for seed in range(1, 5):
        month = generate(seed, crowded=True)
        ledger = Ledger(month.transactions)
        links = find_links(ledger, build_profiles(ledger, DEFAULT.thresholds), DEFAULT)
        linked = {item for link in links for item in (link.income, link.outcome)}
        planted = {item for item, kind in month.suspicious.items() if kind in (CHAIN, SPLIT_MERGE)}
        outside = {item for item, note in month.tricky.items() if note == STRANGER}
        found, real = found + len(linked & planted), real + len(planted)
        wrong, strangers = wrong + len(linked & outside), strangers + len(outside)
    assert found / real >= 0.85
    assert wrong / strangers <= 0.08


def test_crowded_month_keeps_the_same_operations():
    columns = ["timestamp", "sender_account", "receiver_account", "amount"]
    usual, crowded = (generate(5, crowded=flag).transactions[columns] for flag in (False, True))
    assert set(map(tuple, usual.to_numpy())) < set(map(tuple, crowded.to_numpy()))
