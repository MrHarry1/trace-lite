"""Серия ниже порога: крупную сумму дробят на переводы чуть меньше круглого числа.

Смысл в том, чтобы каждый перевод прошёл ниже границы контроля: 49 900 вместо 50 000.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from trace_lite import roles, text
from trace_lite.codes import STRUCTURING
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, role_signal
from trace_lite.scoring import Signal


def limit_above(amount: float, config: Config) -> int | None:
    """Круглый порог, чуть ниже которого лежит сумма: для 49 900 это 50 000."""
    limits = config.thresholds
    for limit in limits.round_limits:
        if limit * (1 - limits.near_limit_share) <= amount < limit:
            return limit
    return None


def find_structuring(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Три и больше сумм за сутки чуть ниже одного порога: от одного счёта или на один счёт.

    Если дробили двое, серия на счёт получателя шире серии каждого из них, и хватает её одной.
    """
    limits = config.thresholds
    window = timedelta(hours=limits.series_hours)
    by_sender: dict[tuple[str, int], list[Transfer]] = defaultdict(list)
    by_receiver: dict[tuple[str, int], list[Transfer]] = defaultdict(list)
    for item in ledger.transfers:
        limit = limit_above(item.amount, config)
        if limit and not profiles[item.receiver].is_merchant and item.id not in profiles[item.sender].payroll:
            by_sender[item.sender, limit].append(item)
            by_receiver[item.receiver, limit].append(item)

    found = [
        (series, account, limit) for groups in (by_sender, by_receiver)
        for (account, limit), items in groups.items() for series in _in_window(items, window, limits.series_min)
    ]
    schemes: list[Scheme] = []
    for series, account, limit in sorted(found, key=lambda one: -len(one[0])):
        ids = {item.id for item in series}
        if not any(ids <= scheme.transfer_ids for scheme in schemes):
            schemes.append(_describe(series, account, limit, config))
    return schemes


def _in_window(items: list[Transfer], window: timedelta, least: int) -> list[list[Transfer]]:
    """Серии, которые помещаются в окно, начиная с самой длинной. Операция входит только в одну."""
    series, rest = [], list(items)
    while True:
        longest, start = range(0), 0
        for end, item in enumerate(rest, start=1):
            while item.time - rest[start].time > window:
                start += 1
            longest = max(longest, range(start, end), key=len)
        if len(longest) < least:
            return series
        series.append([rest[place] for place in longest])
        del rest[longest.start:longest.stop]


def _describe(series: list[Transfer], account: str, limit: int, config: Config) -> Scheme:
    low, high = min(item.amount for item in series), max(item.amount for item in series)
    amounts = text.money(low) if low == high else f"{text.number(low)}–{text.money(high)}"
    span = text.duration(series[-1].time - series[0].time)
    many = text.plural(len(series), "перевод", "перевода", "переводов")
    fact = f"{many} по {amounts} за {span}"
    senders = sorted({item.sender for item in series})
    receivers = sorted({item.receiver for item in series} - set(senders))
    total = sum(item.amount for item in series)
    return Scheme(
        kind=STRUCTURING,
        transfers=tuple(series),
        sources=tuple(series),
        story=f"{fact}: {', '.join(senders)} → {', '.join(receivers)}. "
              f"Вместе {text.money(total)}, но каждый чуть ниже {text.money(limit)}.",
        roles=dict.fromkeys(senders, roles.SPLITTER) | dict.fromkeys(receivers, roles.SERIES_RECEIVER),
        transfer_signals={
            item.id: Signal(STRUCTURING, config.weights.structuring,
                            f"Серия: {fact}, каждый чуть ниже {text.money(limit)}")
            for item in series
        },
        account_signals={
            account: role_signal(
                STRUCTURING, role, f"{verb} {fact}, каждый чуть ниже {text.money(limit)}", config)
            for accounts, role, verb in (
                (senders, roles.SPLITTER, "Отправил"), (receivers, roles.SERIES_RECEIVER, "Получил"))
            for account in accounts
        },
        center=account,
    )
