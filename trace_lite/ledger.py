"""Журнал операций: быстрый доступ к переводам счёта за нужный промежуток времени."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

import pandas as pd

from trace_lite.config import Config, Thresholds


@dataclass(frozen=True, slots=True)
class Transfer:
    """Одна операция."""

    id: str
    time: datetime
    sender: str
    receiver: str
    amount: float
    channel: str
    city: str
    sender_age: float | None


def in_order(item: Transfer) -> tuple[datetime, str]:
    """Порядок операций. Если время совпало до секунды, его задаёт номер."""
    return item.time, item.id


class Ledger:
    """Все операции файла по времени, разложенные по отправителям и получателям."""

    def __init__(self, transactions: pd.DataFrame) -> None:
        rows = zip(
            transactions["transaction_id"],
            (moment.to_pydatetime() for moment in transactions["timestamp"]),
            transactions["sender_account"],
            transactions["receiver_account"],
            transactions["amount"],
            transactions["channel"],
            transactions["city"],
            transactions["sender_account_age_days"],
        )
        transfers = (Transfer(*row[:7], None if pd.isna(row[7]) else float(row[7])) for row in rows)
        self.transfers: list[Transfer] = sorted(transfers, key=in_order)
        self.by_id = {item.id: item for item in self.transfers}
        self.outgoing: dict[str, list[Transfer]] = defaultdict(list)
        self.incoming: dict[str, list[Transfer]] = defaultdict(list)
        for item in self.transfers:
            self.outgoing[item.sender].append(item)
            self.incoming[item.receiver].append(item)
        self.accounts = sorted(self.outgoing.keys() | self.incoming.keys())
        self.median_amount = median(item.amount for item in self.transfers)

    def large_from(self, limits: Thresholds) -> float:
        """С какой суммы перевод в этом файле крупный."""
        return min(self.median_amount * limits.large_vs_median, limits.large_always)

    def is_large(self, item: Transfer, config: Config) -> bool:
        """Крупная ли сумма для этого файла."""
        return item.amount >= self.large_from(config.thresholds)

    def sent_after(self, income: Transfer, window: timedelta) -> list[Transfer]:
        """Что получатель этой операции отправил после неё в пределах окна."""
        items = self.outgoing.get(income.receiver, [])
        first = bisect_right(items, in_order(income), key=in_order)
        last = bisect_right(items, income.time + window, key=lambda item: item.time)
        return items[first:last]

    def received_before(self, outcome: Transfer, window: timedelta) -> list[Transfer]:
        """Что отправитель этой операции получил до неё в пределах окна."""
        items = self.incoming.get(outcome.sender, [])
        first = bisect_left(items, outcome.time - window, key=lambda item: item.time)
        last = bisect_left(items, in_order(outcome), key=in_order)
        return items[first:last]
