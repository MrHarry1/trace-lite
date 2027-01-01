"""Что даёт второе мнение: когда модель и правила согласны и когда они спорят.

Считаем на тех же месяцах 101–120, что и качество правил: их не видели ни правила, ни модель.
Те же месяцы режем на короткие файлы. В них мало истории, и правила ошибаются намного чаще.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from trace_lite.analysis import analyze
from trace_lite.quality.metrics import TEST_MONTHS
from trace_lite.quality.synthetic import DAYS, generate


@dataclass
class Tally:
    """Сколько операций попало под подозрение и сколько из них подозрительные на самом деле."""

    alarms: int = 0
    right: int = 0

    @property
    def share(self) -> float:
        return self.right / max(1, self.alarms)

    def add(self, items: frozenset[str], suspicious: Iterable[str]) -> None:
        self.alarms += len(items)
        self.right += len(items.intersection(suspicious))


@dataclass
class Agreement:
    """Правила и модель на одних и тех же операциях."""

    agreed: Tally  # высокий риск, и модель согласна
    doubted: Tally  # высокий риск, но модель сомневается
    extra: Tally  # подозревает только модель
    suspicious: int = 0  # сколько подозрительных операций было на самом деле

    @property
    def rules(self) -> Tally:
        """Все тревоги правил."""
        return Tally(self.agreed.alarms + self.doubted.alarms, self.agreed.right + self.doubted.right)

    @property
    def model(self) -> Tally:
        """Все тревоги, которые подняла бы одна модель."""
        return Tally(self.agreed.alarms + self.extra.alarms, self.agreed.right + self.extra.right)


def compare_opinions(months: Iterable[int] = TEST_MONTHS, days: int = DAYS) -> Agreement:
    """Сравнивает второе мнение с оценками на месяцах с известными ответами или на кусках по days дней."""
    result = Agreement(Tally(), Tally(), Tally())
    for file in (part for seed in months for part in generate(seed).cut(days)):
        opinion = analyze(file.transactions).opinion
        for tally, items in ((result.agreed, opinion.alarms & opinion.suspected), (result.doubted, opinion.doubts),
                             (result.extra, opinion.extra)):
            tally.add(items, file.suspicious)
        result.suspicious += len(file.suspicious)
    return result
