"""Связи между операциями: какое поступление каким переводом ушло дальше.

Деньги не подписаны, поэтому связь находим по сумме и времени. У посредника в тот же час
бывают и посторонние переводы, и сложить всё подряд нельзя: сумма не сойдётся, а чужой
перевод попадёт в дело. Поэтому каждой сумме ищем одно объяснение, сначала самое простое:

1. ушла дальше целиком: берём перевод, самый близкий по сумме;
2. ушла частями: подбираем части, которые вместе ближе всего к поступлению;
3. сложилась из нескольких поступлений: подбираем их так же.

Каждая операция входит только в одно объяснение, остальные считаем посторонними.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import combinations

from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile

MAX_CHOICES = 12  # части подбираем среди стольких самых крупных переводов часа


@dataclass(frozen=True, slots=True)
class Link:
    """Деньги пришли на счёт одной операцией и ушли с него другой."""

    income: str
    outcome: str
    is_sure: bool  # False: состав частей предположительный, рядом много посторонних переводов


@dataclass(frozen=True, slots=True)
class Parts:
    """Переводы, которые вместе составляют искомую сумму."""

    items: Sequence[Transfer] = ()
    is_sure: bool = True
    end: str | None = None  # счёт, на котором части потом сошлись


def find_links(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Link]:
    """Связывает операции, начиная с крупных сумм.

    Дальше следим и за мелкими частями, на которые крупную сумму раздробили.
    """
    search = _Search(ledger, profiles, config)
    links: list[Link] = []
    moving: set[str] = set()  # переводы, которыми крупная сумма уже ушла дальше
    passed: set[str] = set()  # поступления, про которые уже известно, куда они ушли
    ends: dict[str, str] = {}  # часть раздробленной суммы и счёт, на котором её ждём
    for item in ledger.transfers:
        is_large = ledger.is_large(item, config)
        if is_large and item.id not in moving:
            merged = search.merged(item, moving, passed)
            links += [Link(part.id, item.id, merged.is_sure) for part in merged.items]
            passed.update(part.id for part in merged.items)
            moving.update([item.id] if merged.items else [])
        if is_large or item.id in moving:
            onward = search.onward(item, moving, ends.get(item.id))
            links += [Link(item.id, part.id, onward.is_sure) for part in onward.items]
            moving.update(part.id for part in onward.items)
            if onward.end:
                ends |= dict.fromkeys((part.id for part in onward.items), onward.end)
            passed.update([item.id] if onward.items else [])
    return links


class _Search:
    """Подбирает переводы, которыми сумма ушла дальше или из которых она сложилась."""

    def __init__(self, ledger: Ledger, profiles: dict[str, Profile], config: Config) -> None:
        self._ledger = ledger
        self._profiles = profiles
        self._limits = config.thresholds
        self._window = timedelta(minutes=config.thresholds.transit_minutes)

    def onward(self, income: Transfer, taken: Collection[str], end: str | None = None) -> Parts:
        """Чем получатель отправил эту сумму дальше: одним переводом или частями.

        end: счёт, на котором сошлись остальные части. Перевод туда важнее случайно близкой суммы.
        """
        if self._profiles[income.sender].is_payroll:
            return Parts()
        low, high = income.amount * self._limits.transit_keep, income.amount
        sent = [
            item for item in self._ledger.sent_after(income.receiver, income.time, self._window)
            if high * self._limits.transit_part <= item.amount <= high
            and item.id not in taken and item.receiver != income.sender
            and not self._profiles[item.receiver].is_merchant
        ]
        for choices in ([item for item in sent if item.receiver == end], sent):
            whole = max(choices, key=lambda item: item.amount, default=None)
            if whole and whole.amount >= low:
                return Parts([whole])
        for meeting, together in self._met_again(sent):
            if parts := closest_parts(together, low, high, goal=high):
                return Parts(parts, end=meeting)
        return self._among_strangers(sent, low, high, goal=high)

    def merged(self, outcome: Transfer, moving: Collection[str], passed: Collection[str]) -> Parts:
        """Из каких поступлений сложилась сумма, которую отправил счёт."""
        if self._profiles[outcome.receiver].is_merchant:
            return Parts()
        low, high = outcome.amount, outcome.amount / self._limits.transit_keep
        received = [
            item for item in self._ledger.received_before(outcome.sender, outcome.time, self._window)
            if outcome.amount * self._limits.transit_part <= item.amount
            and item.id not in passed and item.sender != outcome.receiver
            and not self._profiles[item.sender].is_payroll
        ]
        followed = [item for item in received if item.id in moving]
        if parts := closest_parts(followed, low, high, goal=low):
            return Parts(parts)
        return self._among_strangers(received, low, high, goal=low)

    def _met_again(self, sent: Sequence[Transfer]) -> list[tuple[str, Sequence[Transfer]]]:
        """Счета, на которых переводы потом сошлись. Такой след надёжнее совпадения сумм."""
        by_end: dict[str, list[Transfer]] = defaultdict(list)
        for part in sent:
            next_steps = self._ledger.sent_after(part.receiver, part.time, self._window)
            ends = [item.receiver for item in next_steps
                    if part.amount * self._limits.transit_keep <= item.amount <= part.amount]
            for end in dict.fromkeys(ends):
                by_end[end].append(part)
        return sorted(by_end.items(), key=lambda pair: len(pair[1]), reverse=True)

    def _among_strangers(self, items: Sequence[Transfer], low: float, high: float, goal: float) -> Parts:
        """Части, подобранные только по сумме. Если посторонних много, это лишь предположение."""
        parts = closest_parts(items, low, high, goal)
        strangers = sum(item.amount for item in items) - sum(item.amount for item in parts)
        return Parts(parts, is_sure=strangers <= goal * self._limits.transit_strangers)


def closest_parts(items: Sequence[Transfer], low: float, high: float, goal: float) -> Sequence[Transfer]:
    """Два перевода или больше, сумма которых лежит от low до high и ближе всего к goal."""
    choices = sorted(items, key=lambda item: (-item.amount, item.time, item.id))[:MAX_CHOICES]
    best, best_miss = (), float("inf")
    for count in range(2, len(choices) + 1):
        for parts in combinations(choices, count):
            total = sum(item.amount for item in parts)
            if low <= total <= high and abs(total - goal) < best_miss:
                best, best_miss = parts, abs(total - goal)
    return best
