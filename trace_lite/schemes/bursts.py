"""Серии переводов подряд разным людям.

Ночью хватает трёх переводов: так выводят деньги, когда владелец спит и не видит уведомлений.
Украденной картой ночью платят и в магазинах: здесь ждём четырёх покупок подряд на крупную сумму.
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
    """Все серии файла, кроме зарплатных рассылок и дневных покупок."""
    limits = config.thresholds
    pause = timedelta(minutes=limits.burst_gap_minutes)
    large = ledger.large_from(limits)
    schemes = []
    for sender, outgoing in sorted(ledger.outgoing.items()):
        for in_shops in (False, True):
            payments = [item for item in outgoing if profiles[item.receiver].is_merchant == in_shops]
            for series in split_series(payments, lambda run, item: item.time - run[-1].time <= pause):
                receivers = len({item.receiver for item in series})
                at_night = all(is_night(item, config) for item in series)
                if in_shops:
                    is_found = (at_night and len(series) >= limits.night_purchases_min
                                and sum(item.amount for item in series) >= large)
                elif at_night:
                    is_found = receivers >= limits.night_burst_min
                else:
                    is_payroll = any(item.id in profiles[sender].payroll for item in series)
                    is_found = receivers >= limits.day_burst_min and not is_payroll
                if is_found:
                    schemes.append(_describe(series, config, at_night=at_night, in_shops=in_shops))
    return schemes


def _describe(series: list[Transfer], config: Config, *, at_night: bool, in_shops: bool) -> Scheme:
    kind, weight = (NIGHT_BURST, config.weights.night_burst) if at_night else (DAY_BURST, config.weights.day_burst)
    sender = series[0].sender
    receivers = list(dict.fromkeys(item.receiver for item in series))
    total = sum(item.amount for item in series)
    span = text.duration(series[-1].time - series[0].time)
    clock = f"{text.clock(series[0].time)}–{text.clock(series[-1].time)}"
    when = f"за {span} {'ночью' if at_night else 'подряд'} ({clock})"
    if in_shops:
        fact = (f"{text.plural(len(series), 'покупка', 'покупки', 'покупок')} {when} "
                f"в {text.plural(len(receivers), 'магазине', 'магазинах', 'магазинах')}")
        receivers = []  # магазин здесь ни при чём, роли в схеме у него нет
    else:
        fact = (f"{text.plural(len(series), 'перевод', 'перевода', 'переводов')} {when} "
                f"{text.plural(len(receivers), 'получателю', 'получателям', 'получателям')}")
    account_signals = {sender: Signal(
        kind, weight, f"Со счёта прошла серия: {fact}. Доступ к нему мог получить посторонний",
        is_supporting=not at_night)}  # несколько дневных серий подряд всё ещё похожи на обычную жизнь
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
