"""Журнал операций: быстрый доступ к переводам счёта за нужный промежуток времени."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

import pandas as pd

from trace_lite.config import Config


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
        self.transfers: list[Transfer] = sorted(transfers, key=lambda item: (item.time, item.id))
        self.by_id = {item.id: item for item in self.transfers}
        self.outgoing: dict[str, list[Transfer]] = defaultdict(list)
        self.incoming: dict[str, list[Transfer]] = defaultdict(list)
        for item in self.transfers:
            self.outgoing[item.sender].append(item)
            self.incoming[item.receiver].append(item)
        self.accounts = sorted(self.outgoing.keys() | self.incoming.keys())
        self.median_amount = median(item.amount for item in self.transfers)

    def is_large(self, item: Transfer, config: Config) -> bool:
        """Крупная ли сумма для этого файла."""
        return item.amount >= self.median_amount * config.thresholds.large_vs_median

    def sent_after(self, account: str, start: datetime, window: timedelta) -> list[Transfer]:
        """Что счёт отправил после момента start в пределах окна."""
        items = self.outgoing.get(account, [])
        first = bisect_right(items, start, key=lambda item: item.time)
        last = bisect_right(items, start + window, key=lambda item: item.time)
        return items[first:last]

    def received_before(self, account: str, end: datetime, window: timedelta) -> list[Transfer]:
        """Что счёт получил до момента end в пределах окна."""
        items = self.incoming.get(account, [])
        first = bisect_left(items, end - window, key=lambda item: item.time)
        last = bisect_left(items, end, key=lambda item: item.time)
        return items[first:last]
