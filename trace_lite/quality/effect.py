"""Эффект: сколько проверок даёт каждый способ отбора и сколько из них лишние.

Считается на тех же месяцах, что и качество: ответы к ним известны заранее. Простые правила
взяты из примеров в условии кейса, с ними сравнивает и страница «План», и research/compare.py.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from trace_lite.analysis import analyze
from trace_lite.config import DEFAULT, LEVEL_HIGH, LEVEL_MEDIUM
from trace_lite.ledger import Ledger
from trace_lite.profiles import build_profiles
from trace_lite.quality.metrics import TEST_MONTHS
from trace_lite.quality.synthetic import generate
from trace_lite.schemes.bursts import is_night
from trace_lite.schemes.structuring import limit_above

SIMPLE = "Простые правила"
BORDERS = (LEVEL_HIGH, 80, 90, LEVEL_MEDIUM)  # первой стоит граница высокого риска из условия


@dataclass(frozen=True)
class Selection:
    """Операции, которые способ отобрал на проверку, и сколько из них действительно подозрительны."""

    operations: int
    suspicious: int
    alarms: int
    right: int

    @property
    def precision(self) -> float:
        """Доля верных тревог."""
        return self.right / max(1, self.alarms)

    @property
    def recall(self) -> float:
        """Доля найденных подозрительных операций."""
        return self.right / max(1, self.suspicious)

    @property
    def checks(self) -> float:
        """Сколько проверок приходится на 1000 операций."""
        return 1000 * self.alarms / max(1, self.operations)

    @property
    def wasted(self) -> float:
        """Сколько из этих проверок лишние."""
        return 1000 * (self.alarms - self.right) / max(1, self.operations)


def compare_selections(months: Iterable[int] = TEST_MONTHS) -> dict[int | str, Selection]:
    """Итог для каждой границы оценки и для простых правил."""
    operations = suspicious = 0
    alarms: dict[int | str, int] = dict.fromkeys([*BORDERS, SIMPLE], 0)
    right = dict(alarms)
    for seed in months:
        month = generate(seed)
        operations += len(month.transactions)
        suspicious += len(month.suspicious)
        found = analyze(month.transactions).transfers
        chosen = {border: {item for item, one in found.items() if one.score >= border} for border in BORDERS}
        for name, items in {**chosen, SIMPLE: simple_rules(month.transactions)}.items():
            alarms[name] += len(items)
            right[name] += len(items & month.suspicious.keys())
    return {name: Selection(operations, suspicious, alarms[name], right[name]) for name in alarms}


def simple_rules(transactions: pd.DataFrame) -> set[str]:
    """Шесть правил из условия кейса: каждое срабатывание сразу считается тревогой.

    Магазины из правила про многих отправителей исключены.
    """
    ledger = Ledger(transactions)
    limits = DEFAULT.thresholds
    profiles = build_profiles(ledger, limits)
    usual = transactions.groupby("sender_account")["amount"].median()
    alarms = set()
    for item in ledger.transfers:
        is_large = ledger.is_large(item, DEFAULT)
        arrived = ledger.received_before(item.sender, item.time, timedelta(hours=1))
        senders = {
            other.sender for other in ledger.incoming[item.receiver]
            if abs(other.time - item.time) <= timedelta(hours=limits.fan_in_hours)
            and not profiles[item.receiver].is_merchant
        }
        if (
            item.amount >= 10 * usual[item.sender]
            or is_night(item, DEFAULT)
            or (is_large and (item.sender_age or 0) <= limits.new_account_days)
            or (is_large and any(
                other.amount * limits.transit_keep <= item.amount <= other.amount for other in arrived))
            or len(senders) >= limits.fan_in_senders
            or limit_above(item.amount, DEFAULT)
        ):
            alarms.add(item.id)
    return alarms
