"""Второе мнение: обученная модель, которая не знает наших правил.

Это градиентный бустинг, сто небольших деревьев решений. Их обучает ``python -m research.train``
на выдуманных месяцах 1–20, где известно, какие операции подозрительные. Деревья записаны числами
в opinion.json, поэтому для работы программы библиотека для обучения не нужна.

Оценку по-прежнему ставят правила: её можно проверить на бумаге. Модель только соглашается
с тревогой, сомневается в ней или замечает то, что правила пропустили. Возраст счёта и канал она
не видит, а про города знает лишь скорость между двумя оплатами.
"""

from __future__ import annotations

import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import accumulate, pairwise
from pathlib import Path

import numpy as np

from trace_lite.cities import CITIES, distance_km
from trace_lite.config import DEFAULT
from trace_lite.ledger import Ledger, Transfer
from trace_lite.schemes.base import Scheme

MODEL = Path(__file__).with_name("opinion.json")
CASE_DOUBT = "Обученная модель сомневается: такие дела чаще оказываются обычными."
ENOUGH = 0.5  # с такой вероятности модель считает операцию подозрительной
HOUR, DAY = 3_600.0, 86_400.0
NEVER = 9_999.0  # минут: за сутки рядом не было ни одной операции
FASTEST = 9_999.0  # км/ч: две оплаты в разных городах почти одновременно

FEATURES = (
    "Во сколько раз сумма выше обычной для счёта",
    "Во сколько раз сумма выше обычной по файлу",
    "Насколько сумма ниже круглой",
    "Время суток",
    "Сколько отправлено за час",
    "Скольким людям отправлено за час",
    "Сколько отправлено этому же счёту за сутки",
    "Сколько всего операций у отправителя",
    "Какую часть суммы счёт получил за час до этого",
    "Сколько минут прошло после поступления",
    "Сколько раз получателю заплатили за час",
    "Сколько людей заплатили получателю за двое суток",
    "Сколько людей платили получателю за весь файл",
    "В скольких разных днях получателю платили",
    "Сколько операций отправил сам получатель",
    "Какую часть суммы получатель за час отправил дальше",
    "Через сколько минут получатель отправил деньги",
    "Какую часть собранного получатель отправил за сутки",
    "Скорость между городами двух оплат",
    "Сколько дней в файле",
)


@dataclass(frozen=True)
class Opinion:
    """Что модель думает об операциях файла и где она расходится с правилами."""

    chances: dict[str, float]  # насколько операция похожа на подозрительную, от 0 до 1
    alarms: frozenset[str]  # операции, которым правила поставили высокий риск
    suspected: frozenset[str]  # операции, которые подозревает модель

    @property
    def doubts(self) -> frozenset[str]:
        """Тревоги, с которыми модель не согласна."""
        return self.alarms - self.suspected

    @property
    def extra(self) -> frozenset[str]:
        """Операции, которые подозревает только модель."""
        return self.suspected - self.alarms

    def doubts_case(self, scheme: Scheme) -> bool:
        """Сомневается ли модель во всех тревогах дела."""
        alarms = scheme.transfer_ids & self.alarms
        return bool(alarms) and alarms <= self.doubts

    def about(self, item: str) -> str:
        """Мнение об одной операции. Пусто, если подозрений нет ни у правил, ни у модели."""
        if item in self.doubts:
            return "Обученная модель сомневается: такие тревоги чаще оказываются ложными. Проверьте её после остальных."
        if item in self.alarms:
            return "Обученная модель тоже считает операцию подозрительной."
        if item in self.suspected:
            return "Обученная модель считает операцию подозрительной, хотя правилам признаков для высокого риска мало."
        return ""


def second_opinion(ledger: Ledger, alarms: Iterable[str]) -> Opinion:
    """Проверяет моделью все операции и сравнивает её ответы с тревогами правил."""
    chances = dict(zip((item.id for item in ledger.transfers), model().chances(table(ledger)).tolist(), strict=True))
    return Opinion(
        chances, frozenset(alarms), frozenset(item for item, chance in chances.items() if chance >= ENOUGH))


# --- Модель -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tree:
    """Дерево решений. В каждом узле один вопрос: признак не больше границы?"""

    feature: np.ndarray  # номер признака, у листа −1
    border: np.ndarray
    left: np.ndarray  # куда идти, если не больше
    right: np.ndarray
    value: np.ndarray  # что добавляет лист

    def answers(self, rows: np.ndarray) -> np.ndarray:
        """Лист каждой строки таблицы."""
        place, every = np.zeros(len(rows), dtype=int), np.arange(len(rows))
        while (self.feature[place] >= 0).any():
            is_left = rows[every, self.feature[place]] <= self.border[place]
            place = np.where(self.feature[place] < 0, place, np.where(is_left, self.left[place], self.right[place]))
        return self.value[place]


@dataclass(frozen=True)
class Model:
    """Обученная модель: сумма ответов всех деревьев."""

    start: float
    trees: tuple[Tree, ...]
    importance: dict[str, float]  # какая часть решений держится на признаке

    def chances(self, rows: np.ndarray) -> np.ndarray:
        """Насколько каждая строка похожа на подозрительную операцию, от 0 до 1."""
        total = self.start + sum(tree.answers(rows) for tree in self.trees)
        return 1 / (1 + np.exp(-total))


@cache
def model() -> Model:
    """Модель из файла. Читается один раз."""
    return read(MODEL.read_text(encoding="utf-8"))


def read(content: str) -> Model:
    """Собирает модель из записанных деревьев."""
    saved = json.loads(content)
    return Model(
        saved["start"], tuple(Tree(*(np.array(column) for column in tree)) for tree in saved["trees"]),
        saved["importance"])


# --- Признаки -----------------------------------------------------------------------------------


class _Side:
    """Поступления или отправки одного счёта. Быстро отвечает, что было рядом по времени."""

    def __init__(self, items: Sequence[Transfer], partner: str) -> None:
        self.times = [_seconds(item) for item in items]
        self.sums = [0.0, *accumulate(item.amount for item in items)]
        self.partners = [getattr(item, partner) for item in items]
        self.everyone = len(set(self.partners))

    def count(self, start: float, end: float) -> int:
        return bisect_right(self.times, end) - bisect_left(self.times, start)

    def amount(self, start: float, end: float) -> float:
        return self.sums[bisect_right(self.times, end)] - self.sums[bisect_left(self.times, start)]

    def before(self, moment: float) -> float:
        """Минут от последней операции до этого момента, не больше суток."""
        place = bisect_right(self.times, moment) - 1
        return (moment - self.times[place]) / 60 if place >= 0 and moment - self.times[place] <= DAY else NEVER

    def after(self, moment: float) -> float:
        """Минут от этого момента до следующей операции, не больше суток."""
        place = bisect_left(self.times, moment)
        is_near = place < len(self.times) and self.times[place] - moment <= DAY
        return (self.times[place] - moment) / 60 if is_near else NEVER

    def people(self, window: float) -> list[int]:
        """Для каждой операции: со сколькими разными счетами связан этот счёт в пределах окна вокруг неё."""
        inside: Counter[str] = Counter()
        counts, different, first, last = [], 0, 0, 0
        for moment in self.times:
            while last < len(self.times) and self.times[last] <= moment + window:
                inside[self.partners[last]] += 1
                different += inside[self.partners[last]] == 1
                last += 1
            while self.times[first] < moment - window:
                inside[self.partners[first]] -= 1
                different -= inside[self.partners[first]] == 0
                first += 1
            counts.append(different)
        return counts


def table(ledger: Ledger) -> np.ndarray:
    """Признаки всех операций: строка на операцию в порядке журнала, столбцы как в FEATURES."""
    nothing = _Side([], "sender")
    sent = {name: _Side(items, "receiver") for name, items in ledger.outgoing.items()}
    received = {name: _Side(items, "sender") for name, items in ledger.incoming.items()}
    amounts = {name: sorted(item.amount for item in items) for name, items in ledger.outgoing.items()}
    paid_days = {name: len({item.time.date() for item in items}) for name, items in ledger.incoming.items()}
    receivers = _people(ledger.outgoing, sent, HOUR)
    payers = _people(ledger.incoming, received, 2 * DAY)
    speed = _speeds(ledger)
    file_days = (ledger.transfers[-1].time.date() - ledger.transfers[0].time.date()).days + 1
    pairs: dict[tuple[str, str], list[float]] = defaultdict(list)
    for item in ledger.transfers:
        pairs[item.sender, item.receiver].append(_seconds(item))

    rows = []
    for item in ledger.transfers:
        now, pair = _seconds(item), pairs[item.sender, item.receiver]
        mine, got = sent[item.sender], received.get(item.sender, nothing)
        theirs, passed = received[item.receiver], sent.get(item.receiver, nothing)
        rows.append((
            item.amount / _usual(amounts[item.sender], item.amount, ledger.median_amount),
            item.amount / ledger.median_amount,
            _below_round(item.amount),
            item.time.hour + item.time.minute / 60,
            mine.count(now - HOUR, now + HOUR),
            receivers[item.id],
            bisect_right(pair, now + DAY) - bisect_left(pair, now - DAY),
            len(mine.times),
            got.amount(now - HOUR, now) / item.amount,
            got.before(now),
            theirs.count(now - HOUR, now + HOUR),
            payers[item.id],
            theirs.everyone,
            paid_days[item.receiver],
            len(passed.times),
            passed.amount(now, now + HOUR) / item.amount,
            passed.after(now),
            passed.amount(now, now + DAY) / theirs.amount(now - 2 * DAY, now + 2 * DAY),
            speed[item.id],
            file_days,
        ))
    return np.array(rows, dtype=float)


def _seconds(item: Transfer) -> float:
    """Время операции числом. Часовой пояс компьютера на него не влияет."""
    return (item.time - item.time.min).total_seconds()


def _people(items: dict[str, list[Transfer]], sides: dict[str, _Side], window: float) -> dict[str, int]:
    """Со сколькими людьми связан счёт рядом с каждой своей операцией."""
    return {item.id: count for name, side in sides.items()
            for item, count in zip(items[name], side.people(window), strict=True)}


def _usual(amounts: list[float], own: float, whole_file: float) -> float:
    """Медиана остальных отправок счёта. Если их меньше трёх, медиана файла."""
    rest = len(amounts) - 1
    if rest < DEFAULT.thresholds.own_history_min:
        return whole_file
    skipped = bisect_left(amounts, own)
    low, high = ((rest - 1) // 2, rest // 2)
    return (amounts[low + (low >= skipped)] + amounts[high + (high >= skipped)]) / 2


def _below_round(amount: float) -> float:
    """На какую долю сумма не дотянула до ближайшей круглой."""
    limit = next((limit for limit in DEFAULT.thresholds.round_limits if limit > amount), None)
    return (limit - amount) / limit if limit else 1.0


def _speeds(ledger: Ledger) -> Counter[str]:
    """С какой скоростью пришлось бы ехать между этой оплатой счёта и соседней."""
    speed: Counter[str] = Counter()
    for items in ledger.outgoing.values():
        for earlier, later in pairwise(item for item in items if item.city in CITIES):
            hours = max((later.time - earlier.time).total_seconds(), 60) / 3600
            needed = min(distance_km(earlier.city, later.city) / hours, FASTEST)
            for item in (earlier, later):
                speed[item.id] = max(speed[item.id], needed)
    return speed
