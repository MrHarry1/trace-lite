"""Настройка с набором значений: параметр спрятанной схемы или порог анализа."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import inf

from trace_lite import text

Values = Mapping[str, int]  # какое значение выбрано у каждой настройки


@dataclass(frozen=True)
class Knob:
    """Что можно менять, какие есть значения и с какого начинаем.

    У параметра схемы есть границы: пока он внутри них, система обещает схему найти.
    """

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
