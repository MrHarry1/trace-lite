"""Два города (собственный признак): одним счётом платили в разных городах быстрее самолёта.

Один человек так не может, значит, картой или её копией пользуется кто-то ещё. Суммы при
этом обычные, время дневное, поэтому простые правила такие операции не видят.

Важно: дело не в самом городе, а в скорости. Город считается контекстом, и без второго
признака (например, необычной суммы) операция остаётся в среднем риске.
"""

from __future__ import annotations

from itertools import pairwise

from trace_lite import roles, text
from trace_lite.cities import CITIES, distance_km
from trace_lite.codes import TWO_CITIES
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Signal

IN_PERSON = {"card", "atm"}  # при этих каналах человек стоит у терминала или банкомата


def find_two_cities(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Пары соседних операций счёта, между которыми нельзя успеть доехать."""
    limits = config.thresholds
    schemes = []
    for sender, outgoing in sorted(ledger.outgoing.items()):
        known = [item for item in outgoing if item.city in CITIES]  # операция без города соседей не заслоняет
        for earlier, later in pairwise(known):
            distance = distance_km(earlier.city, later.city)
            if distance < limits.min_distance_km:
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
        sources=(odd,),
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
