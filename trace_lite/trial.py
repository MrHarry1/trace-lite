"""Испытание: прячем в файл выдуманную схему и смотрим, найдёт ли её система.

Схему задаёт человек, а счета и время выбираются случайно среди спокойных счетов файла. Анализу
ничего не подсказываем: он получает обычный список операций. Так видно, какие схемы система ловит,
а какие от неё ускользают и почему.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
from math import ceil, inf
from random import Random

import pandas as pd

from trace_lite import roles, text
from trace_lite.analysis import Analysis, analyze
from trace_lite.cities import CITIES, distance_km
from trace_lite.codes import AMOUNT, CHAIN, FAN_IN, RING, SPLIT_MERGE, TWO_CITIES
from trace_lite.config import DEFAULT, HIGH
from trace_lite.ledger import Transfer
from trace_lite.loading import COLUMNS
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Assessment

LIMITS = DEFAULT.thresholds
HIDDEN, STRANGER = "X", "Y"  # с этих букв начинаются номера спрятанных и посторонних операций

AMOUNTS = (20_000, 30_000, 40_000, 60_000, 80_000, 100_000, 150_000, 200_000, 300_000, 400_000, 600_000, 1_000_000)
MINUTES = (5, 10, 15, 20, 30, 40, 50, 60, 70, 80, 90, 120)
HOURS = (1, 2, 3, 6, 9, 12, 18, 24, 30, 36, 48)
PERCENTS = (0, 1, 2, 3, 5, 10, 15, 20, 25, 30, 40)

Values = Mapping[str, int]


@dataclass(frozen=True)
class Knob:
    """Параметр схемы. Пока он внутри границ, система обещает схему найти."""

    name: str
    unit: str
    values: Sequence[int]
    start: int
    low: float = -inf
    high: float = inf

    def fits(self, value: int) -> bool:
        """Не вышел ли параметр за границы системы."""
        return self.low <= value <= self.high

    def show(self, value: float) -> str:
        """Значение с единицей: «60 мин», «25%»."""
        gap = "" if self.unit in ("", "%") else text.NBSP
        return f"{text.number(value)}{gap}{self.unit}"

    @property
    def border(self) -> str:
        """Что система ищет, словами. Если подходит любое значение, пусто."""
        if self.low > -inf:
            return f"от {self.show(self.low)}"
        return f"до {self.show(self.high)}" if self.high < inf else ""


@dataclass(frozen=True)
class Plot:
    """Замысел: вид схемы, что в ней можно менять и как записать её операциями."""

    kind: str
    about: str
    knobs: Mapping[str, Knob]
    play: Callable[..., None]

    @property
    def start(self) -> Values:
        """Параметры, с которых начинаем."""
        return {key: knob.start for key, knob in self.knobs.items()}

    def crossed(self, values: Values) -> list[str]:
        """Параметры, которые вышли за границы системы."""
        return [key for key, knob in self.knobs.items() if not knob.fits(values[key])]


@dataclass(frozen=True)
class Outcome:
    """Что система увидела в файле со спрятанной схемой."""

    kind: str
    analysis: Analysis
    hidden: tuple[Transfer, ...]  # операции схемы по времени
    strangers: frozenset[str]  # посторонние переводы рядом с ней
    case: Scheme | None  # дело, в которое попала схема

    @property
    def found(self) -> Assessment | None:
        """Оценка дела."""
        return self.analysis.riskiest(self.case) if self.case else None

    @property
    def picture(self) -> Scheme:
        """Что показать на графе: найденное дело, а если его нет, то саму спрятанную схему."""
        return self.case or Scheme(self.kind, self.hidden, self.hidden[:1], "", {}, {}, {})

    @property
    def caught(self) -> int:
        """Сколько операций схемы собрано в одно дело."""
        return len({item.id for item in self.hidden} & self.case.transfer_ids) if self.case else 0

    @property
    def is_whole(self) -> bool:
        return self.caught == len(self.hidden)

    @property
    def false_alarms(self) -> int:
        """Сколько посторонних переводов получили высокий риск по ошибке, в этом деле или в соседнем."""
        return sum(self.analysis.transfers[item].level == HIGH for item in self.strangers)

    @property
    def flagged(self) -> int:
        """Сколько операций схемы получили высокий риск, даже если сама схема не видна."""
        return sum(self.analysis.transfers[item.id].level == HIGH for item in self.hidden)


@dataclass(frozen=True)
class Series:
    """Итог нескольких испытаний с одними параметрами на разных счетах."""

    tries: int = 0
    whole: int = 0  # сколько раз схему нашли целиком
    strangers: int = 0
    false_alarms: int = 0


def run(analysis: Analysis, plot: Plot, values: Values, seed: int = 1) -> Outcome:
    """Прячет схему среди операций файла и анализирует то, что получилось."""
    stage = Stage(analysis, seed)
    plot.play(stage, **values)
    checked = check(analysis, stage)
    hidden = tuple(item for item in checked.ledger.transfers if item.id.startswith(HIDDEN))
    strangers = frozenset(item.id for item in checked.ledger.transfers if item.id.startswith(STRANGER))
    names = {item.id for item in hidden}
    touched = [scheme for scheme in checked.schemes if scheme.kind != AMOUNT and names & scheme.transfer_ids]
    case = max(touched, default=None, key=lambda scheme: (len(names & scheme.transfer_ids), scheme.kind == plot.kind))
    return Outcome(plot.kind, checked, hidden, strangers, case)


def check(analysis: Analysis, stage: Stage) -> Analysis:
    """Анализ файла вместе с операциями, которые в него дописали."""
    known, added = analysis.transactions[list(COLUMNS)], pd.DataFrame(stage.rows, columns=list(COLUMNS))
    return analyze(pd.concat([known, added], ignore_index=True))


def repeat(analysis: Analysis, plot: Plot, values: Values, tries: int) -> Series:
    """Прячет одну и ту же схему много раз, каждый раз на других счетах и в другие дни."""
    total = Series()
    for seed in range(1, tries + 1):
        outcome = run(analysis, plot, values, seed)
        total = replace(total, tries=seed, whole=total.whole + outcome.is_whole,
                        strangers=total.strangers + len(outcome.strangers),
                        false_alarms=total.false_alarms + outcome.false_alarms)
    return total


class Stage:
    """Спокойные счета файла и операции, которые мы к нему дописываем."""

    def __init__(self, analysis: Analysis, seed: int) -> None:
        self.random = Random(seed)
        self.rows: list[tuple[object, ...]] = []
        self.ledger, self.profiles = analysis.ledger, analysis.profiles
        self.shops = [name for name, role in analysis.roles.items() if role == roles.MERCHANT]
        self._calm = [  # счета с историей, у которых нет ни одного подозрительного признака
            name for name, role in analysis.roles.items()
            if role == roles.ORDINARY and not analysis.schemes_of(name)
            and len(self.ledger.outgoing.get(name, [])) > LIMITS.own_history_min
        ]
        self.random.shuffle(self._calm)

    def take(self, count: int) -> list[str]:
        """Ещё не занятые счета для схемы."""
        return [self._calm.pop() for _ in range(count)]

    def take_quiet(self, start: datetime, end: datetime, *, in_cities: bool = False) -> str:
        """Счёт, у которого в эти дни нет своих операций. Иначе они изменили бы параметры, которые задал человек."""
        around = timedelta(hours=LIMITS.fan_in_hours)
        name = next(
            name for name in reversed(self._calm)
            if not any(start - around <= item.time <= end + around
                       for item in [*self.ledger.outgoing[name], *self.ledger.incoming[name]])
            and (not in_cities or self.profiles[name].home_city in CITIES))
        self._calm.remove(name)
        return name

    def usual(self, account: str) -> float:
        """Обычная сумма счёта: медиана того, что он отправлял."""
        amounts = sorted(item.amount for item in self.ledger.outgoing[account])
        return (amounts[(len(amounts) - 1) // 2] + amounts[len(amounts) // 2]) / 2

    def morning(self, lasts: timedelta) -> datetime:
        """Случайное утро, после которого схема успеет закончиться до конца файла."""
        first, last = self.ledger.transfers[0].time, self.ledger.transfers[-1].time
        days = max(0, (last - first - lasts).days - 1)
        midnight = first.replace(hour=0, minute=0, second=0) + timedelta(days=self.random.randint(0, days) + 1)
        return midnight + timedelta(hours=9, seconds=self.random.randint(0, 7200))

    def pay(self, time: datetime, sender: str, receiver: str, amount: float, *,
            channel: str = "mobile", city: str | None = None, letter: str = HIDDEN) -> None:
        """Дописывает операцию. Город и возраст счёта остаются такими, какие они у отправителя."""
        profile = self.profiles[sender]
        number = f"{letter}{sum(row[0].startswith(letter) for row in self.rows) + 1:03}"
        self.rows.append((number, pd.Timestamp(time), sender, receiver, float(amount), channel,
                          city or profile.home_city, float(profile.age_on(time.date()) or 0)))

    def strangers(self, account: str, time: datetime, count: int) -> None:
        """Обычные переводы счёта в тот же час, к схеме они не относятся."""
        for _ in range(count):
            sender, receiver = self.random.sample([account, self.random.choice(self._calm)], 2)
            amount = self.ledger.median_amount * self.random.uniform(0.5, 4)
            self.pay(time + timedelta(minutes=self.random.uniform(1, 59)), sender, receiver, round(amount, -2),
                     letter=STRANGER)


def _after_fee(amount: float, fee: int) -> float:
    """Сумма без доли посредника, с округлением до 100 ₸ вверх."""
    return ceil(amount * (100 - fee) / 10_000) * 100


# --- Схемы --------------------------------------------------------------------------------------


def _chain(stage: Stage, amount: float, middle: int, pause: int, fee: int, strangers: int) -> None:
    accounts, step = stage.take(middle + 2), timedelta(minutes=pause)
    time = stage.morning(step * middle)
    for sender, receiver in pairwise(accounts):
        stage.pay(time, sender, receiver, amount)
        stage.strangers(receiver, time, strangers if receiver != accounts[-1] else 0)
        time, amount = time + step, _after_fee(amount, fee)


def _split_merge(stage: Stage, amount: float, parts: int, pause: int, fee: int, strangers: int) -> None:
    source, splitter, end, *middle = stage.take(parts + 3)
    step = timedelta(minutes=pause)
    time = stage.morning(step * 2)
    stage.pay(time, source, splitter, amount)
    stage.strangers(splitter, time, strangers)
    shares = [stage.random.uniform(0.7, 1.3) for _ in middle]
    left = _after_fee(amount, fee)
    for number, (account, share) in enumerate(zip(middle, shares, strict=True), start=1):
        part = left if number == parts else round(_after_fee(amount, fee) * share / sum(shares), -2)
        sent = time + step * number / parts
        stage.pay(sent, splitter, account, part)
        stage.strangers(account, sent, strangers)
        stage.pay(sent + step, account, end, _after_fee(part, fee))
        left -= part


def _ring(stage: Stage, amount: float, size: int, pause: int, fee: int) -> None:
    accounts, step = stage.take(size), timedelta(hours=pause)
    time = stage.morning(step * size)
    for sender, receiver in pairwise([*accounts, accounts[0]]):
        stage.pay(time, sender, receiver, amount)
        time, amount = time + step, _after_fee(amount, fee)


def _fan_in(stage: Stage, payers: int, hours: int, times: int, share: int, delay: int) -> None:
    start, span, rest = stage.morning(timedelta(hours=hours + delay)), timedelta(hours=hours), timedelta(hours=delay)
    collector = stage.take_quiet(start, start + span + rest)
    end, *people = stage.take(payers + 1)
    arrived = [(start + span * number / (payers - 1), stage.random.randint(200, 400) * 100.0)
               for number in range(payers)]
    for person, (time, amount) in zip(people, arrived, strict=True):
        stage.pay(time, person, collector, amount)
    moved = 0.0
    for number in range(1, times + 1):  # все выводы, кроме последнего, ещё до конца сбора
        time = start + (span + rest if number == times else span * number / times)
        ready = sum(amount for moment, amount in arrived if moment < time)
        part = _after_fee(ready, 100 - share) - moved
        if part > 0:
            stage.pay(time, collector, end, part)
            moved += part


def _two_cities(stage: Stage, speed: int, ratio: int) -> None:
    time = stage.morning(timedelta(hours=12))
    owner = stage.take_quiet(time, time, in_cities=True)
    home = stage.profiles[owner].home_city
    far = stage.random.choice([city for city in CITIES if distance_km(home, city) > 5 * LIMITS.min_distance_km])
    road = timedelta(hours=distance_km(home, far) / speed)
    near_shop, far_shop = stage.random.sample(stage.shops, 2)
    stage.pay(time, owner, near_shop, stage.usual(owner), channel="card")
    stage.pay(time + road, owner, far_shop, stage.usual(owner) * ratio, channel="card", city=far)


def plots(analysis: Analysis) -> dict[str, Plot]:
    """Схемы, которые можно спрятать. Границы те же, по которым работает анализ."""
    large = analysis.ledger.large_from(LIMITS)
    amount = Knob("Сумма", "₸", AMOUNTS, 400_000, low=large)
    pause = Knob("Пауза у посредника", "мин", MINUTES, 20, high=LIMITS.transit_minutes)
    fee = Knob("Посредник оставляет себе", "%", PERCENTS, 3, high=round(100 * (1 - LIMITS.transit_keep)))
    strangers = Knob("Посторонних переводов у посредника", "", range(6), 2)
    return {plot.kind: plot for plot in (
        Plot(CHAIN, "Деньги идут через посредников, и каждый почти сразу отправляет их дальше.", {
            "amount": amount, "middle": Knob("Посредников", "", range(1, 8), 3),
            "pause": pause, "fee": fee, "strangers": strangers,
        }, _chain),
        Plot(SPLIT_MERGE, "Сумму раздробили, провели через разные счета и собрали на одном.", {
            "amount": amount, "parts": Knob("На сколько частей разделили", "", range(2, 9), 3),
            "pause": pause, "fee": fee, "strangers": strangers,
        }, _split_merge),
        Plot(RING, "Деньги обошли несколько счетов и вернулись к первому отправителю.", {
            "amount": amount,
            "size": Knob("Счетов в круге", "", range(3, 10), 4, high=LIMITS.ring_max_steps),
            "pause": Knob("Пауза между переводами", "ч", HOURS, 3, high=LIMITS.ring_hours),
            "fee": Knob("Теряется на каждом шаге", "%", PERCENTS, 2, high=round(100 * (1 - LIMITS.ring_keep))),
        }, _ring),
        Plot(FAN_IN, "Много людей платят на один счёт, и деньги уходят дальше, иногда ещё до конца сбора.", {
            "payers": Knob("Сколько человек заплатили", "", range(2, 16), 8, low=LIMITS.fan_in_senders),
            "hours": Knob("За сколько часов собрали", "ч", (6, 12, 18, 24, 36, 48, 60, 72, 96), 24,
                          high=LIMITS.fan_in_hours),
            "share": Knob("Вывели из собранного", "%", (30, 40, 50, 60, 70, 80, 90, 100), 90,
                          low=round(100 * LIMITS.cash_out_share)),
            "delay": Knob("Последний вывод после сбора", "ч", HOURS, 2, high=LIMITS.cash_out_hours),
            "times": Knob("Сколько раз выводили", "", range(1, 5), 2),
        }, _fan_in),
        Plot(TWO_CITIES, "Одним счётом заплатили картой в двух далёких городах.", {
            "speed": Knob("Скорость между городами", "км/ч",
                          (300, 500, 700, 800, 1000, 1200, 1500, 2000, 2500, 3000), 2000, low=LIMITS.max_speed_kmh),
            "ratio": Knob("Во сколько раз сумма больше обычной", "", range(1, 11), 1),
        }, _two_cities),
    )}
