"""Формула скора: как признаки складываются в оценку от 0 до 100."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import prod

from trace_lite.codes import NAMES
from trace_lite.config import LEVEL_HIGH, level_of

MAX_REASONS = 3
BEHAVIOUR_MIN = 0.20  # столько должно дать само поведение, чтобы город и возраст счёта подняли оценку до высокой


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
        """Поведение почти обычное, поэтому город и возраст счёта не поднимают оценку до высокой."""
        return any(signal.is_supporting for signal in self.signals) and not _is_behaviour_enough(self.signals)

    def explanation(self) -> list[tuple[str, str, str]]:
        """От одной до трёх строк для аналитика: баллы, причина, название признака."""
        if not self.signals:
            return [("0", self.reasons[0], "")]
        lines = []
        for row, reason in zip(_rows(self.contributions()), self.reasons, strict=True):
            points = sum(part for _, part in row)
            names = ", ".join(signal.name for signal, _ in row)
            lines.append((f"+{points}" if points else "< 1", reason, names.capitalize()))
        return lines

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

    Город, канал и возраст счёта отмечены как усиливающие. Если других признаков нет или это
    одна мелочь вроде ночного времени, оценка не поднимается выше средней: это правило против
    дискриминации.
    """
    found = list(signals)
    score = round(100 * _share(found))
    return score if _is_behaviour_enough(found) else min(score, LEVEL_HIGH - 1)


def _share(signals: Iterable[Signal]) -> float:
    """Какую часть пути до 100 проходят признаки вместе."""
    return 1 - prod(1 - signal.weight for signal in signals)


def _is_behaviour_enough(signals: Iterable[Signal]) -> bool:
    """Хватает ли признаков поведения, чтобы город и возраст счёта усилили их до высокого риска."""
    return round(_share(signal for signal in signals if not signal.is_supporting), 6) >= BEHAVIOUR_MIN


def assess(signals: Sequence[Signal], calm_reason: str) -> Assessment:
    """Оценка по готовым признакам. Причины идут в том же порядке, что и признаки."""
    reasons = tuple(". ".join(signal.text for signal in row) for row in _rows(signals))
    return Assessment(combine(signals), tuple(signals), reasons or (calm_reason,))


def _rows(found: Sequence) -> list[Sequence]:
    """Раскладывает признаки по строкам. Строк не больше трёх: если признаков больше, мелкие собраны в последней."""
    alone = len(found) if len(found) <= MAX_REASONS else MAX_REASONS - 1
    return [*([item] for item in found[:alone]), *([found[alone:]] if found[alone:] else [])]
