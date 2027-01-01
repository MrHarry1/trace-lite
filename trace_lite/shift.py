"""Сдвиг порогов: тот же файл с другими настройками и то, чем новый список отличается от обычного.

Это проба. Оценки в results.csv и на страницах всегда считаются по настройкам из config.py.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from trace_lite.analysis import Analysis, analyze
from trace_lite.config import DEFAULT, HIGH, Config
from trace_lite.knobs import Knob, Values
from trace_lite.ledger import Transfer

LIMITS = DEFAULT.thresholds
SUDDEN = 3  # место границы «сумма сама по себе даёт высокий риск» среди ступеней amount_steps


def _knob(name: str, unit: str, now: float, *others: int) -> Knob:
    """Порог вместе с другими значениями. Обычное берём из настроек, поэтому разойтись с ними нельзя."""
    usual = round(100 * now) if unit == "%" else round(now)
    return Knob(name, unit, sorted({*others, usual}), usual)


KNOBS = {
    "amount": _knob("Сумма выше обычной для счёта, раз", "", LIMITS.amount_steps[SUDDEN],
                    6, 8, 12, 15, 20, 25),
    "large_vs_median": _knob("Крупная сумма: выше обычной по файлу, раз", "", LIMITS.large_vs_median,
                             3, 4, 7, 10),
    "transit_minutes": _knob("Посредник отправил деньги дальше за", "мин", LIMITS.transit_minutes,
                             15, 30, 45, 90, 120, 180),
    "transit_keep": _knob("Посредник отправил дальше не меньше", "%", LIMITS.transit_keep, 60, 70, 90, 95),
    "ring_hours": _knob("Круг: пауза между переводами до", "ч", LIMITS.ring_hours, 3, 6, 12, 48, 72),
    "fan_in_senders": _knob("Сбор: плательщиков не меньше", "", LIMITS.fan_in_senders, 3, 4, 6, 8, 10, 12),
    "cash_out_share": _knob("Сбор: вывели не меньше", "%", LIMITS.cash_out_share, 50, 60, 80, 90, 95),
    "series_min": _knob("Серия ниже порога: переводов не меньше", "", LIMITS.series_min, 2, 4, 5),
    "night_burst_min": _knob("Ночная серия: получателей не меньше", "", LIMITS.night_burst_min, 2, 4, 5, 6),
    "max_speed_kmh": _knob("Два города: скорость больше", "км/ч", LIMITS.max_speed_kmh, 300, 500, 700, 1200, 2000),
}
USUAL: Values = {name: knob.start for name, knob in KNOBS.items()}


def settings(values: Values) -> Config:
    """Настройки анализа с такими порогами."""
    numbers = {name: value / 100 if KNOBS[name].unit == "%" else value for name, value in {**USUAL, **values}.items()}
    steps = list(LIMITS.amount_steps)
    steps[SUDDEN] = numbers.pop("amount")
    return replace(DEFAULT, thresholds=replace(LIMITS, amount_steps=tuple(steps), **numbers))


@dataclass(frozen=True)
class Shift:
    """Один и тот же файл с обычными порогами и со сдвинутыми."""

    usual: Analysis
    shifted: Analysis

    @property
    def added(self) -> list[Transfer]:
        """Операции, которые попали в список на проверку только после сдвига."""
        return self._only_in(self.shifted, self.usual)

    @property
    def gone(self) -> list[Transfer]:
        """Операции, которые после сдвига из списка ушли."""
        return self._only_in(self.usual, self.shifted)

    @staticmethod
    def _only_in(one: Analysis, other: Analysis) -> list[Transfer]:
        return [item for item in one.ledger.transfers
                if one.transfers[item.id].level == HIGH != other.transfers[item.id].level]


def shift(usual: Analysis, transactions: pd.DataFrame, values: Values) -> Shift:
    """Оценивает файл заново со сдвинутыми порогами."""
    return Shift(usual, analyze(transactions, settings(values)))
