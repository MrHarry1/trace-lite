"""Сбор: за двое суток одному счёту перевели деньги много разных людей.

Если собранное быстро ушло дальше, это похоже на сбор денег обманутых людей. Если ушла только
часть, оценка средняя. Если суммы равные и остались на счёте, это похоже на складчину на подарок,
и риск остаётся низким. Если один человек дал больше половины, это не сбор, а один перевод
и мелочь вокруг него.

Выводить могут и до конца сбора: пришло, ушло, пришло ещё. Поэтому идём по времени и
засчитываем в вывод не больше того, что к этой минуте уже собрано.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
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
    is_clear: bool = False  # вывели почти всё: каждый счёт получает вес своей роли


def find_fan_in(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все сборы файла. Магазины и бизнес не считаем: им платят многие, и это нормально."""
    schemes = []
    for account, received in sorted(ledger.incoming.items()):
        incoming = [item for item in received if item.id not in profiles[item.sender].payroll]  # зарплата не взнос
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
    """Самая широкая группа, в которой никто не дал больше половины денег."""
    group = _widest_window(incoming, config)
    (payer, most), = _paid_by(group).most_common(1) or [("", 0.0)]
    if most * 2 <= sum(item.amount for item in group):
        return group
    return _widest_group([item for item in incoming if item.sender != payer], config)


def _paid_by(group: list[Transfer]) -> Counter[str]:
    """Сколько денег дал каждый отправитель."""
    paid: Counter[str] = Counter()
    for item in group:
        paid[item.sender] += item.amount
    return paid


def _widest_window(incoming: list[Transfer], config: Config) -> list[Transfer]:
    """Группа поступлений с наибольшим числом отправителей в пределах окна. Из равных берём самую быструю."""
    window = timedelta(hours=config.thresholds.fan_in_hours)
    best: list[Transfer] = []
    best_size = (config.thresholds.fan_in_senders - 1, len(incoming), timedelta())
    senders: Counter[str] = Counter()
    start = 0
    for end, item in enumerate(incoming, start=1):
        senders[item.sender] += 1
        while item.time - incoming[start].time > window:
            senders[incoming[start].sender] -= 1
            start += 1
        size = (sum(1 for count in senders.values() if count), end - start, incoming[start].time - item.time)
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
    paid = _paid_by(group)
    until = group[-1].time + timedelta(hours=limits.cash_out_hours) - group[0].time
    sent = [  # покупки в магазине, мелочь и возврат денег плательщику выводом не считаем
        item for item in ledger.sent_after(group[0], until)
        if item.amount >= total * limits.cash_out_part and not profiles[item.receiver].is_merchant
        and item.amount > paid[item.receiver]
    ]
    withdrawals, moved = _withdrawn(group, sent)
    gone = moved / total
    if gone >= limits.cash_out_begun:
        is_clear = gone >= limits.cash_out_share
        return _Outcome(FAN_IN, weights.fan_in if is_clear else weights.collection_waiting, roles.COLLECTOR,
                        _cash_out_story(group, withdrawals, gone), withdrawals, is_clear)
    story = "за сутки после сбора " + (
        "дальше ушло меньше половины" if withdrawals else "крупных переводов дальше не было")
    if _is_equal(group):
        story = f"суммы равные, {story}: похоже на складчину"
        return _Outcome(COLLECTION, weights.collection_equal, roles.HOLDER, story, [])
    return _Outcome(COLLECTION, weights.collection_waiting, roles.HOLDER, story, [])


def _withdrawn(group: list[Transfer], sent: list[Transfer]) -> tuple[list[Transfer], float]:
    """Переводы, которыми вывели собранное, и сумма вывода.

    Если счёт отправил больше, чем собрал к этой минуте, остальное он добавил из своих денег.
    """
    withdrawals, moved, collected = [], 0.0, 0.0
    arrived = {item.id for item in group}
    for item in by_time([*group, *sent]):
        if item.id in arrived:
            collected += item.amount
        elif collected > moved:
            withdrawals.append(item)
            moved = min(collected, moved + item.amount)
    return withdrawals, moved


def _cash_out_story(group: list[Transfer], withdrawals: list[Transfer], share: float) -> str:
    """Сколько ушло и когда: после сбора, ещё до его конца или в несколько приёмов."""
    end = group[-1].time
    gone = f"{text.percent(share)} суммы ушли дальше"
    if withdrawals[-1].time < end:
        return f"{gone} ещё до конца сбора"
    later = text.after(withdrawals[-1].time - end)
    if withdrawals[0].time < end:
        return f"{gone}: первый вывод ещё до конца сбора, последний {later} после него"
    return f"затем {gone} {later}"


def _describe(account: str, group: list[Transfer], outcome: _Outcome, config: Config) -> Scheme:
    """Собирает схему: кто какую роль сыграл и чем это объяснить."""
    kind, weight, role = outcome.kind, outcome.weight, outcome.role
    total = sum(item.amount for item in group)
    senders = list(dict.fromkeys(item.sender for item in group))
    people = text.plural(len(senders), "счёт", "счёта", "счетов")
    from_people = text.plural(len(senders), "счёта", "счетов", "счетов")
    span = text.duration(group[-1].time - group[0].time)
    fact = f"{people} за {span} перевели {text.money(total)}"

    def part(played: str, reason: str) -> Signal:
        """Признак для счёта. Пока вывели не всё, вес роли слишком велик, и счёт получает вес самого дела."""
        by_role = role_signal(kind, played, reason, config)
        return by_role if outcome.is_clear else replace(by_role, weight=min(weight, by_role.weight))

    transfer_signals = {
        item.id: Signal(kind, weight, f"Часть сбора: {fact} на один счёт, {outcome.story}") for item in group
    }
    account_roles = {account: role}
    account_signals = {
        account: part(role, f"Получил {text.money(total)} от {from_people} за {span}, {outcome.story}")}
    for item in outcome.withdrawals:
        transfer_signals[item.id] = Signal(kind, weight, f"Вывод сбора: {fact}, {outcome.story}")
        if item.receiver not in senders:
            account_roles[item.receiver] = roles.FINAL
            account_signals[item.receiver] = part(
                roles.FINAL, f"Сюда ушли деньги, собранные с {from_people}: {text.money(item.amount)}")
    for sender in senders:
        account_roles[sender] = roles.PAYER
        if outcome.withdrawals or not _is_equal(group):
            account_signals[sender] = part(
                roles.PAYER,
                f"Перевёл деньги на {account}, куда за {span} платили {people}. Владелец мог пострадать")

    return Scheme(
        kind=kind,
        transfers=by_time([*group, *outcome.withdrawals]),
        sources=tuple(group),
        story=f"{fact} на {account}, {outcome.story}.",
        roles=account_roles,
        transfer_signals=transfer_signals,
        account_signals=account_signals,
    )
