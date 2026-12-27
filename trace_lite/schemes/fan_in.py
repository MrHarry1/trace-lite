"""Сбор: за двое суток одному счёту перевели деньги много разных людей.

Если собранное быстро ушло дальше, это похоже на сбор денег обманутых людей. Если суммы
равные и остались на счёте, это похоже на складчину на подарок, и риск остаётся низким.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from trace_lite import roles, text
from trace_lite.codes import COLLECTION, FAN_IN
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, by_time, role_signal
from trace_lite.scoring import Signal


def find_fan_in(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все сборы файла. Магазины и бизнес не считаем: им платят многие, и это нормально."""
    schemes = []
    for account, incoming in sorted(ledger.incoming.items()):
        rest = [] if profiles[account].is_merchant else list(incoming)
        while group := _widest_group(rest, config):
            taken = {item.id for item in group}
            if not _is_business([item for item in incoming if item.id not in taken], config):
                schemes.append(_describe(account, group, ledger, profiles, config))
            rest = [item for item in rest if item.id not in taken]
    return schemes


def _is_business(other_days: list[Transfer], config: Config) -> bool:
    """Многие платят счёту и в другие дни: это постоянная работа, а не разовый сбор."""
    payers = {item.sender for item in other_days}
    days = {item.time.date() for item in other_days}
    return len(payers) >= config.thresholds.merchant_payers and len(days) >= config.thresholds.merchant_days


def _widest_group(incoming: list[Transfer], config: Config) -> list[Transfer]:
    """Группа поступлений с наибольшим числом отправителей в пределах окна."""
    window = timedelta(hours=config.thresholds.fan_in_hours)
    best: list[Transfer] = []
    best_size = (config.thresholds.fan_in_senders - 1, len(incoming))
    senders: Counter[str] = Counter()
    start = 0
    for end, item in enumerate(incoming, start=1):
        senders[item.sender] += 1
        while item.time - incoming[start].time > window:
            senders[incoming[start].sender] -= 1
            start += 1
        size = (sum(1 for count in senders.values() if count), end - start)
        if size > best_size:
            best, best_size = incoming[start:end], size
    return best


def _describe(
    account: str, group: list[Transfer], ledger: Ledger, profiles: dict[str, Profile], config: Config
) -> Scheme:
    limits, weights = config.thresholds, config.weights
    total = sum(item.amount for item in group)
    senders = list(dict.fromkeys(item.sender for item in group))
    people = text.plural(len(senders), "счёт", "счёта", "счетов")
    span = text.duration(group[-1].time - group[0].time)

    until = group[-1].time + timedelta(hours=limits.cash_out_hours) - group[0].time
    outgoing = [  # покупки в магазине и мелкие переводы выводом не считаем
        item for item in ledger.sent_after(account, group[0].time, until)
        if item.amount >= total * limits.cash_out_part and not profiles[item.receiver].is_merchant
    ]
    moved = sum(item.amount for item in outgoing)
    is_cashed_out = moved >= total * limits.cash_out_share
    is_equal = len({item.amount for item in group}) == 1

    if is_cashed_out:
        kind, weight, holder = FAN_IN, weights.fan_in, roles.COLLECTOR
        tail = (f"затем {text.percent(min(1.0, moved / total))} суммы ушли дальше "
                f"{text.after(outgoing[-1].time - group[-1].time)}")
    elif is_equal:
        kind, weight, holder = COLLECTION, weights.collection_equal, roles.HOLDER
        tail = "суммы равные и остались на счёте: похоже на складчину"
    else:
        kind, weight, holder = COLLECTION, weights.collection_waiting, roles.HOLDER
        tail = "деньги пока на счёте"

    fact = f"{people} за {span} перевели {text.money(total)}"
    transfer_signals = {
        item.id: Signal(kind, weight, f"Часть сбора: {fact} на один счёт, {tail}") for item in group
    }
    account_roles = {account: holder}
    account_signals = {
        account: Signal(kind, weight if holder == roles.HOLDER else weights.by_role[holder],
                        f"Получил {text.money(total)} от {len(senders)} счетов за {span}, {tail}",
                        is_supporting=holder in roles.PASSIVE)
    }
    if is_cashed_out:
        for item in outgoing:
            transfer_signals[item.id] = Signal(kind, weight, f"Вывод сбора: {fact}, {tail}")
            if item.receiver not in senders:
                account_roles[item.receiver] = roles.FINAL
                account_signals[item.receiver] = role_signal(
                    kind, roles.FINAL,
                    f"Сюда ушли деньги, собранные с {len(senders)} счетов: {text.money(item.amount)}", config)
    for sender in senders:
        account_roles[sender] = roles.PAYER
        if not is_equal or is_cashed_out:
            account_signals[sender] = role_signal(
                kind, roles.PAYER,
                f"Перевёл деньги на {account}, куда за {span} платили {people}. Владелец мог пострадать", config)

    return Scheme(
        kind=kind,
        transfers=by_time([*group, *(outgoing if is_cashed_out else [])]),
        amount=total,
        story=f"{fact} на {account}, {tail}.",
        roles=account_roles,
        transfer_signals=transfer_signals,
        account_signals=account_signals,
    )
