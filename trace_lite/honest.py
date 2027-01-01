"""Честные истории, похожие на схемы: зарплата, складчина, аренда и другие.

Вторая половина испытания. Найти схему мало, нужно ещё не тронуть обычных людей. Прячем истории
в тот же файл и смотрим, какую оценку они получат. Две из них система принимает за подозрительные,
и мы показываем это открыто: по самим операциям их от обмана не отличить.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from trace_lite.analysis import Analysis
from trace_lite.schemes.two_cities import CITIES, distance_km
from trace_lite.scoring import Assessment
from trace_lite.trial import Stage, check

MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


@dataclass(frozen=True)
class Story:
    """Одна история и самая высокая оценка среди её операций."""

    name: str
    about: str
    found: Assessment


def honest_stories(analysis: Analysis, seed: int = 1) -> list[Story]:
    """Прячет все истории в файл сразу и проверяет его заново."""
    stage = Stage(analysis, seed)
    numbers: dict[str, list[str]] = {}
    for name, (_, play) in STORIES.items():
        before = len(stage.rows)
        play(stage)
        numbers[name] = [row[0] for row in stage.rows[before:]]
    scored = check(analysis, stage).transfers
    return sorted((
        Story(name, STORIES[name][0], max((scored[item] for item in items), key=lambda found: found.score))
        for name, items in numbers.items()
    ), key=lambda story: story.found.score)


def _salary(stage: Stage) -> None:
    firm, *workers = stage.take(13)
    time = stage.morning(HOUR)
    for number, worker in enumerate(workers):
        stage.pay(time + 3 * MINUTE * number, firm, worker, stage.random.randint(1500, 4200) * 100)


def _gift(stage: Stage) -> None:
    organiser, *friends = stage.take(11)
    time = stage.morning(2 * 24 * HOUR)
    for number, friend in enumerate(friends):
        stage.pay(time + 3 * HOUR * number, friend, organiser, 5_000)


def _flight(stage: Stage) -> None:
    time = stage.morning(6 * HOUR)
    owner = stage.take_quiet(time, time, in_cities=True)
    home = stage.profiles[owner].home_city
    far = max((city for city in CITIES if distance_km(home, city) < 2000), key=lambda city: distance_km(home, city))
    for pause, city in ((0, home), (5, far)):
        stage.pay(time + pause * HOUR, owner, stage.random.choice(stage.shops), stage.usual(owner),
                  channel="card", city=city)


def _debts(stage: Stage) -> None:
    person, *friends = stage.take(6)
    time = stage.morning(12 * HOUR) + 9 * HOUR
    for number, friend in enumerate(friends):
        stage.pay(time + 4 * MINUTE * number, person, friend, stage.usual(person))


def _purchase(stage: Stage) -> None:
    buyer, = stage.take(1)
    stage.pay(stage.morning(HOUR), buyer, stage.random.choice(stage.shops), 40 * stage.usual(buyer), channel="card")


def _rent(stage: Stage) -> None:
    parent, student, owner = stage.take(3)
    time = stage.morning(HOUR)
    stage.pay(time, parent, student, 120_000)
    stage.pay(time + 40 * MINUTE, student, owner, 120_000)


def _car(stage: Stage) -> None:
    buyer, seller = stage.take(2)
    stage.pay(stage.morning(HOUR), buyer, seller, 2_500_000)


STORIES: dict[str, tuple[str, Callable[[Stage], None]]] = {
    "Зарплата": ("Фирма за полчаса заплатила 12 сотрудникам", _salary),
    "Складчина": ("Десять друзей скинулись на подарок по 5 000 ₸", _gift),
    "Перелёт": ("Заплатил дома, улетел и через 5 часов заплатил в другом городе", _flight),
    "Долги": ("Вечером раздал долги пятерым друзьям", _debts),
    "Крупная покупка": ("Заплатил в магазине в 40 раз больше обычного", _purchase),
    "Аренда": ("Родители прислали студенту деньги, через 40 минут он заплатил хозяину квартиры", _rent),
    "Машина": ("Купил машину у частного лица", _car),
}
