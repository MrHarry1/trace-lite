"""Формула скора: как признаки складываются в оценку от 0 до 100."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from trace_lite.codes import NAMES
from trace_lite.config import LEVEL_HIGH, level_of

MAX_REASONS = 3


@dataclass(frozen=True, slots=True)
class Signal:
    """Сработавший признак: вес и объяснение для аналитика."""

    code: str
    weight: float
    text: str
    is_supporting: bool = False  # усиливает другие признаки, но один высокий риск не даёт

    @property
    def name(self) -> str:
        return NAMES[self.code]


@dataclass(frozen=True)
class Assessment:
    """Оценка операции или счёта и признаки, из которых она сложилась."""

    score: int
    signals: tuple[Signal, ...]  # от главного к второстепенным
    reasons: tuple[str, ...]  # от одной до трёх причин словами

    @property
    def level(self) -> str:
        return level_of(self.score)

    @property
    def is_limited(self) -> bool:
        """Сработали только усиливающие признаки, поэтому оценка не может подняться до высокой."""
        return bool(self.signals) and all(signal.is_supporting for signal in self.signals)

    def contributions(self) -> list[tuple[Signal, int]]:
        """Вклад каждого признака в баллах. Сумма вкладов равна скору."""
        parts, left, shown = [], 1.0, 0
        for signal in self.signals:
            left *= 1 - signal.weight
            reached = min(round(100 * (1 - left)), self.score)
            parts.append((signal, reached - shown))
            shown = reached
        return parts


def combine(signals: Iterable[Signal]) -> int:
    """Скор из весов: каждый признак проходит свою долю от оставшегося пути до 100.

    Город, канал и возраст счёта отмечены как усиливающие. Если других признаков нет,
    оценка не поднимается выше средней: это правило против дискриминации.
    """
    left, only_supporting = 1.0, True
    for signal in signals:
        left *= 1 - signal.weight
        only_supporting &= signal.is_supporting
    score = round(100 * (1 - left))
    return min(score, LEVEL_HIGH - 1) if only_supporting else score


def assess(signals: Sequence[Signal], calm_reason: str) -> Assessment:
    """Оценка по готовым признакам. Причины идут в том же порядке, что и признаки."""
    reasons = tuple(signal.text for signal in signals[:MAX_REASONS]) or (calm_reason,)
    return Assessment(combine(signals), tuple(signals), reasons)
