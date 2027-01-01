"""Точность и полнота: сколько тревог верные и какую долю схем система нашла.

Ответы жюри к демо-файлу скрыты, поэтому меряем на своих данных. Пороги настраивались
на месяцах 1–20, а качество считается на месяцах 101–120, которых при настройке не было.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import pandas as pd

from trace_lite.analysis import analyze
from trace_lite.codes import NAMES
from trace_lite.config import DEFAULT, LEVEL_HIGH, Config
from trace_lite.quality.synthetic import Labelled, generate

TEST_MONTHS = range(101, 121)
ORDINARY = "Обычная операция рядом со схемой или просто крупная"

Detector = Callable[[Labelled], set[str]]


@dataclass(frozen=True)
class Quality:
    """Итог проверки на нескольких месяцах."""

    operations: int
    by_kind: pd.DataFrame  # схема, операций, найдено, полнота
    false_alarms: pd.DataFrame  # ситуация, тревог

    @property
    def suspicious(self) -> int:
        return int(self.by_kind["операций"].sum())

    @property
    def found(self) -> int:
        return int(self.by_kind["найдено"].sum())

    @property
    def wrong(self) -> int:
        return int(self.false_alarms["тревог"].sum())

    @property
    def precision(self) -> float:
        """Доля тревог, которые оказались верными."""
        return self.found / max(1, self.found + self.wrong)

    @property
    def recall(self) -> float:
        """Доля подозрительных операций, которые система нашла."""
        return self.found / self.suspicious

    @property
    def false_rate(self) -> float:
        """Доля честных операций, которые система подозревала зря."""
        return self.wrong / (self.operations - self.suspicious)

    def if_fraud_is(self, share: float) -> tuple[float, float]:
        """Доля верных тревог и число тревог на 1000 операций, если подозрительных в файле share.

        Схемы и честных людей система узнаёт так же, как раньше, меняется только то, сколько их.
        """
        right, wrong = share * self.recall, (1 - share) * self.false_rate
        return right / (right + wrong), 1000 * (right + wrong)


def trace_lite_alarms(month: Labelled, config: Config = DEFAULT) -> set[str]:
    """Операции с высоким риском по нашей системе."""
    analysis = analyze(month.transactions, config)
    return {item for item, found in analysis.transfers.items() if found.score >= LEVEL_HIGH}


def measure(months: Iterable[int] = TEST_MONTHS, detector: Detector = trace_lite_alarms) -> Quality:
    """Сравнивает тревоги с правильными ответами и собирает ошибки обоих видов."""
    total, found, wrong = Counter(), Counter(), Counter()
    operations = 0
    for seed in months:
        month = generate(seed)
        alarms = detector(month)
        operations += len(month.transactions)
        total.update(month.suspicious.values())
        found.update(kind for item, kind in month.suspicious.items() if item in alarms)
        wrong.update(month.tricky.get(item, ORDINARY) for item in alarms if item not in month.suspicious)
    by_kind = pd.DataFrame({
        "схема": [NAMES[kind] for kind in total],
        "операций": list(total.values()),
        "найдено": [found[kind] for kind in total],
    })
    by_kind["полнота"] = by_kind["найдено"] / by_kind["операций"]
    return Quality(
        operations=operations,
        by_kind=by_kind.sort_values("полнота", ascending=False, ignore_index=True),
        false_alarms=pd.DataFrame(wrong.most_common(), columns=["ситуация", "тревог"]),
    )
