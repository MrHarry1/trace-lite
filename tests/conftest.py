"""Общее для тестов: демо-файл организаторов и маленькие выдуманные файлы."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from trace_lite import Analysis, analyze, load_transactions
from trace_lite.loading import COLUMNS

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data" / "transactions.csv"
NOON = datetime(2026, 11, 12, 12, 0)


class Book:
    """Маленький файл: спокойный фон, в который тест дописывает свои операции."""

    def __init__(self) -> None:
        self.rows: list[dict[str, object]] = []
        people = [f"P{number:02}" for number in range(20)]
        for index, sender in enumerate(people):
            for step in range(1, 5):  # каждый платит четверым раз в пять дней, суммы около 10 000
                self.pay(datetime(2026, 11, 1, 9) + timedelta(days=5 * step - 4, minutes=17 * index),
                         sender, people[(index + 3 * step) % 20], 8_000 + 500 * ((index + step) % 9))

    def pay(
        self, time: datetime, sender: str, receiver: str, amount: float,
        *, city: str = "Актобе", channel: str = "mobile", age: int = 400,
    ) -> str:
        """Добавляет операцию и возвращает её номер."""
        row = f"N{len(self.rows) + 1:04}", time, sender, receiver, float(amount), channel, city, float(age)
        self.rows.append(dict(zip(COLUMNS, row, strict=True)))
        return row[0]

    def analyze(self) -> Analysis:
        """Анализ того, что получилось."""
        return analyze(pd.DataFrame(self.rows))


@pytest.fixture
def book() -> Book:
    """Файл, в котором пока нет ничего подозрительного."""
    return Book()


@pytest.fixture(scope="session")
def demo() -> Analysis:
    """Анализ демо-файла: один на все тесты, менять его нельзя."""
    return analyze(load_transactions(DEMO).transactions)
