"""Схема: несколько операций, которые вместе складываются в подозрительную картину."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from trace_lite import roles
from trace_lite.codes import NAMES
from trace_lite.config import Config
from trace_lite.ledger import Transfer, in_order
from trace_lite.scoring import Signal


@dataclass(frozen=True)
class Scheme:
    """Найденная схема: операции, роли счетов и объяснения."""

    kind: str
    transfers: tuple[Transfer, ...]  # по времени
    sources: tuple[Transfer, ...]  # операции, которыми деньги вошли в схему
    story: str
    roles: dict[str, str]  # счёт и его роль
    transfer_signals: dict[str, Signal] = field(repr=False)
    account_signals: dict[str, Signal] = field(repr=False)
    center: str = ""  # счёт, вокруг которого собрана серия: с одной операции может начаться две

    @property
    def id(self) -> str:
        return "-".join(part for part in (self.kind, self.transfers[0].id, self.center) if part)

    @property
    def name(self) -> str:
        return NAMES[self.kind]

    @property
    def amount(self) -> float:
        """Сколько денег вошло в схему. Дальше те же деньги ходят внутри, второй раз их не считаем."""
        return sum(item.amount for item in self.sources)

    @property
    def started(self) -> datetime:
        return self.transfers[0].time

    @property
    def finished(self) -> datetime:
        return self.transfers[-1].time

    @property
    def transfer_ids(self) -> set[str]:
        return {item.id for item in self.transfers}


def role_signal(kind: str, role: str, reason: str, config: Config) -> Signal:
    """Признак для счёта: вес берётся из его роли в схеме."""
    return Signal(kind, config.weights.by_role[role], reason, is_supporting=role in roles.PASSIVE)


def by_time(items: Iterable[Transfer]) -> tuple[Transfer, ...]:
    """Операции в порядке времени."""
    return tuple(sorted(items, key=in_order))


def split_series(
    items: Iterable[Transfer], fits: Callable[[list[Transfer], Transfer], bool]
) -> list[list[Transfer]]:
    """Режет операции по времени на серии: новая начинается, когда следующая не подходит."""
    series: list[list[Transfer]] = []
    for item in items:
        if series and fits(series[-1], item):
            series[-1].append(item)
        else:
            series.append([item])
    return series
