"""Серии переводов подряд разным людям.

Ночью хватает трёх переводов: так выводят деньги, когда владелец спит и не видит уведомлений.
Днём нужно больше, и оценка ниже: человек мог просто раздать долги.
"""

from __future__ import annotations

from datetime import timedelta

from trace_lite import roles, text
from trace_lite.codes import DAY_BURST, NIGHT_BURST
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, role_signal, split_series
from trace_lite.scoring import Signal


def is_night(item: Transfer, config: Config) -> bool:
    """Операция с полуночи до шести утра."""
    return config.thresholds.night_start <= item.time.hour < config.thresholds.night_end


def find_bursts(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все серии файла, кроме зарплатных рассылок и покупок в магазинах."""
    limits = config.thresholds
    pause = timedelta(minutes=limits.burst_gap_minutes)
    schemes = []
    for sender, outgoing in sorted(ledger.outgoing.items()):
        to_people = [item for item in outgoing if not profiles[item.receiver].is_merchant]
        for series in split_series(to_people, lambda run, item: item.time - run[-1].time <= pause):
            receivers = len({item.receiver for item in series})
            if receivers >= limits.night_burst_min and all(is_night(item, config) for item in series):
                schemes.append(_describe(series, NIGHT_BURST, config))
            elif receivers >= limits.day_burst_min and not profiles[sender].is_payroll:
                schemes.append(_describe(series, DAY_BURST, config))
    return schemes


def _describe(series: list[Transfer], kind: str, config: Config) -> Scheme:
    at_night = kind == NIGHT_BURST
    weight = config.weights.night_burst if at_night else config.weights.day_burst
    sender = series[0].sender
    receivers = list(dict.fromkeys(item.receiver for item in series))
    total = sum(item.amount for item in series)
    span = text.duration(series[-1].time - series[0].time)
    clock = f"{text.clock(series[0].time)}–{text.clock(series[-1].time)}"
    fact = (f"{text.plural(len(series), 'перевод', 'перевода', 'переводов')} за {span} "
            f"{'ночью' if at_night else 'подряд'} ({clock}) "
            f"{text.plural(len(receivers), 'получателю', 'получателям', 'получателям')}")
    account_signals = {sender: Signal(kind, weight, f"Отправил {fact}. Доступ к счёту мог получить посторонний")}
    if at_night:
        account_signals |= {
            account: role_signal(kind, roles.NIGHT_RECEIVER, f"Получил деньги из ночной серии {sender}: {fact}", config)
            for account in receivers
        }
    return Scheme(
        kind=kind,
        transfers=tuple(series),
        sources=tuple(series),
        story=f"Со счёта {sender} ушли {text.money(total)}: {fact}.",
        roles={sender: roles.SERIES_SENDER}
        | dict.fromkeys(receivers, roles.NIGHT_RECEIVER if at_night else roles.SERIES_RECEIVER),
        transfer_signals={item.id: Signal(kind, weight, f"Серия: {fact}") for item in series},
        account_signals=account_signals,
    )
