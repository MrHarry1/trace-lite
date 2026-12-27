"""Сбор: за двое суток одному счёту перевели деньги много разных людей.

Если собранное быстро ушло дальше, это похоже на сбор денег обманутых людей. Если суммы
равные и остались на счёте, это похоже на складчину на подарок, и риск остаётся низким.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from trace_lite import roles, text
from trace_lite.codes import COLLECTION, FAN_IN
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, by_time, role_signal
from trace_lite.scoring import Signal


@dataclass(frozen=True)
class _Outcome:
    """Что стало с собранными деньгами."""

    kind: str
    weight: float
    role: str  # роль счёта, который собрал деньги
    story: str  # продолжение фразы «столько-то счетов перевели столько-то»
    withdrawals: list[Transfer]  # переводы, которыми деньги вывели дальше


def find_fan_in(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все сборы файла. Магазины и бизнес не считаем: им платят многие, и это нормально."""
    schemes = []
    for account, incoming in sorted(ledger.incoming.items()):
        rest = [] if profiles[account].is_merchant else list(incoming)
        while group := _widest_group(rest, config):
            taken = {item.id for item in group}
            if not _is_business([item for item in incoming if item.id not in taken], config):
                schemes.append(_describe(account, group, _outcome(account, group, ledger, profiles, config), config))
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


def _is_equal(group: list[Transfer]) -> bool:
    """Все перевели одну и ту же сумму, как при складчине."""
    return len({item.amount for item in group}) == 1


def _outcome(
    account: str, group: list[Transfer], ledger: Ledger, profiles: dict[str, Profile], config: Config
) -> _Outcome:
    """Проверяет, ушли деньги дальше или остались на счёте."""
    limits, weights = config.thresholds, config.weights
    total = sum(item.amount for item in group)
    until = group[-1].time + timedelta(hours=limits.cash_out_hours) - group[0].time
    withdrawals = [  # покупки в магазине и мелкие переводы выводом не считаем
        item for item in ledger.sent_after(account, group[0].time, until)
        if item.amount >= total * limits.cash_out_part and not profiles[item.receiver].is_merchant
    ]
    moved = sum(item.amount for item in withdrawals)
    if moved >= total * limits.cash_out_share:
        story = (f"затем {text.percent(min(1.0, moved / total))} суммы ушли дальше "
                 f"{text.after(withdrawals[-1].time - group[-1].time)}")
        return _Outcome(FAN_IN, weights.fan_in, roles.COLLECTOR, story, withdrawals)
    if _is_equal(group):
        story = "суммы равные и остались на счёте: похоже на складчину"
        return _Outcome(COLLECTION, weights.collection_equal, roles.HOLDER, story, [])
    return _Outcome(COLLECTION, weights.collection_waiting, roles.HOLDER, "деньги пока на счёте", [])


def _describe(account: str, group: list[Transfer], outcome: _Outcome, config: Config) -> Scheme:
    """Собирает схему: кто какую роль сыграл и чем это объяснить."""
    kind, weight, role = outcome.kind, outcome.weight, outcome.role
    total = sum(item.amount for item in group)
    senders = list(dict.fromkeys(item.sender for item in group))
    people = text.plural(len(senders), "счёт", "счёта", "счетов")
    span = text.duration(group[-1].time - group[0].time)
    fact = f"{people} за {span} перевели {text.money(total)}"

    transfer_signals = {
        item.id: Signal(kind, weight, f"Часть сбора: {fact} на один счёт, {outcome.story}") for item in group
    }
    account_roles = {account: role}
    account_signals = {
        account: Signal(kind, weight if role == roles.HOLDER else config.weights.by_role[role],
                        f"Получил {text.money(total)} от {len(senders)} счетов за {span}, {outcome.story}",
                        is_supporting=role in roles.PASSIVE)
    }
    for item in outcome.withdrawals:
        transfer_signals[item.id] = Signal(kind, weight, f"Вывод сбора: {fact}, {outcome.story}")
        if item.receiver not in senders:
            account_roles[item.receiver] = roles.FINAL
            account_signals[item.receiver] = role_signal(
                kind, roles.FINAL,
                f"Сюда ушли деньги, собранные с {len(senders)} счетов: {text.money(item.amount)}", config)
    for sender in senders:
        account_roles[sender] = roles.PAYER
        if outcome.withdrawals or not _is_equal(group):
            account_signals[sender] = role_signal(
                kind, roles.PAYER,
                f"Перевёл деньги на {account}, куда за {span} платили {people}. Владелец мог пострадать", config)

    return Scheme(
        kind=kind,
        transfers=by_time([*group, *outcome.withdrawals]),
        amount=total,
        story=f"{fact} на {account}, {outcome.story}.",
        roles=account_roles,
        transfer_signals=transfer_signals,
        account_signals=account_signals,
    )
