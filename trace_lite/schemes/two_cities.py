"""Два города (собственный признак): одним счётом платили в разных городах быстрее самолёта.

Один человек так не может, значит, картой или её копией пользуется кто-то ещё. Суммы при
этом обычные, время дневное, поэтому простые правила такие операции не видят.

Важно: дело не в самом городе, а в скорости. Город считается контекстом, и без второго
признака (например, необычной суммы) операция остаётся в среднем риске.
"""

from __future__ import annotations

from itertools import pairwise
from math import asin, cos, radians, sin, sqrt

from trace_lite import roles, text
from trace_lite.codes import TWO_CITIES
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Signal

EARTH_RADIUS_KM = 6371.0
IN_PERSON = {"card", "atm"}  # при этих каналах человек стоит у терминала или банкомата

# Широта и долгота центра города.
CITIES: dict[str, tuple[float, float]] = {
    "Актау": (43.65, 51.16),
    "Актобе": (50.28, 57.21),
    "Алматы": (43.24, 76.95),
    "Астана": (51.17, 71.43),
    "Атырау": (47.12, 51.88),
    "Байконур": (45.62, 63.32),
    "Балхаш": (46.85, 74.98),
    "Жезказган": (47.80, 67.71),
    "Караганда": (49.80, 73.10),
    "Кокшетау": (53.28, 69.39),
    "Конаев": (43.88, 77.06),
    "Костанай": (53.21, 63.62),
    "Кызылорда": (44.85, 65.51),
    "Павлодар": (52.29, 76.95),
    "Петропавловск": (54.87, 69.16),
    "Рудный": (52.97, 63.12),
    "Семей": (50.41, 80.23),
    "Талдыкорган": (45.02, 78.37),
    "Тараз": (42.90, 71.37),
    "Темиртау": (50.06, 72.96),
    "Туркестан": (43.30, 68.25),
    "Уральск": (51.23, 51.37),
    "Усть-Каменогорск": (49.95, 82.61),
    "Шымкент": (42.32, 69.60),
    "Экибастуз": (51.72, 75.32),
}


def distance_km(first: str, second: str) -> float | None:
    """Расстояние по прямой. None, если одного из городов нет в справочнике."""
    if first not in CITIES or second not in CITIES:
        return None
    (lat1, lon1), (lat2, lon2) = CITIES[first], CITIES[second]
    half_lat, half_lon = radians(lat2 - lat1) / 2, radians(lon2 - lon1) / 2
    chord = sin(half_lat) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(half_lon) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(chord))


def find_two_cities(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Пары соседних операций счёта, между которыми нельзя успеть доехать."""
    limits = config.thresholds
    schemes = []
    for sender, outgoing in sorted(ledger.outgoing.items()):
        for earlier, later in pairwise(outgoing):
            distance = distance_km(earlier.city, later.city)
            if distance is None or distance < limits.min_distance_km:
                continue
            hours = max((later.time - earlier.time).total_seconds(), 60) / 3600
            if distance / hours > limits.max_speed_kmh:
                schemes.append(_describe(earlier, later, distance, profiles[sender], config))
    return schemes


def _describe(
    earlier: Transfer, later: Transfer, distance: float, profile: Profile, config: Config
) -> Scheme:
    weights = config.weights
    # Подозрительна операция не из привычного города. Если непривычны обе, то вторая.
    odd, usual = (earlier, later) if later.city == profile.home_city else (later, earlier)
    odd_when, usual_when = ("после", "до") if odd is earlier else ("до", "после")
    pause = text.duration(later.time - earlier.time)
    road = f"около {text.number(round(distance, -1))}{text.NBSP}км, быстрее самолёта"
    weight = weights.two_cities if {earlier.channel, later.channel} <= IN_PERSON else weights.two_cities_online
    return Scheme(
        kind=TWO_CITIES,
        transfers=(earlier, later),
        amount=odd.amount,
        story=f"Со счёта {odd.sender} за {pause} заплатили в двух городах: {earlier.city} и {later.city}, "
              f"{road}. Картой мог воспользоваться посторонний.",
        roles={odd.sender: roles.TRAVELER},
        transfer_signals={
            odd.id: Signal(
                TWO_CITIES, weight, is_supporting=True,
                text=f"{odd.city}: за {pause} {odd_when} этого счётом платили в городе {usual.city}, {road}"),
            usual.id: Signal(
                TWO_CITIES, weights.two_cities_pair, is_supporting=True,
                text=f"За {pause} {usual_when} этой операции тем же счётом платили в городе {odd.city}, {road}"),
        },
        account_signals={},  # оценку счёту даёт сама операция, см. scoring
    )
