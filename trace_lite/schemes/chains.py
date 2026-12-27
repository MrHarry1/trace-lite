"""Цепочки посредников: деньги пришли на счёт и почти полностью ушли дальше за час.

Сначала связываем пары операций «получил и отправил дальше», потом собираем пары в цепочки.
Если сумму разделили на части, а части сошлись на одном счёте, это отдельная схема
«раздробили и собрали» (наш собственный признак).
"""

from __future__ import annotations

from datetime import timedelta

import networkx as nx

from trace_lite import roles, text
from trace_lite.codes import CHAIN, SPLIT_MERGE
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, by_time, role_signal
from trace_lite.scoring import Signal


def find_chains(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все цепочки и дробления файла."""
    links = nx.DiGraph(_forwarded(ledger, profiles, config) + _merged(ledger, profiles, config))
    flows = [
        _Flow(by_time(ledger.by_id[item] for item in ids), links)
        for ids in nx.weakly_connected_components(links)
    ]
    return [_describe(flow, config) for flow in flows]


def _forwarded(
    ledger: Ledger, profiles: dict[str, Profile], config: Config
) -> list[tuple[str, str]]:
    """Счёт получил крупную сумму и отправил её дальше: целиком или частями.

    Начинается всё с крупной суммы, а дальше следим и за мелкими частями, на которые её раздробили.
    """
    limits = config.thresholds
    window = timedelta(minutes=limits.transit_minutes)
    links: list[tuple[str, str]] = []
    moving: set[str] = set()  # операции, в которых крупная сумма уже идёт дальше
    for income in ledger.transfers:
        is_watched = ledger.is_large(income, config) or income.id in moving
        if not is_watched or profiles[income.sender].is_payroll:
            continue
        spent = [
            item for item in ledger.sent_after(income.receiver, income.time, window)
            if item.receiver != income.sender and not profiles[item.receiver].is_merchant
        ]
        needed = income.amount * limits.transit_keep
        whole = next((item for item in spent if needed <= item.amount <= income.amount), None)
        parts = [whole] if whole else [item for item in spent if item.amount < needed]
        if parts and needed <= sum(item.amount for item in parts) <= income.amount:
            links += [(income.id, item.id) for item in parts]
            moving.update(item.id for item in parts)
    return links


def _merged(
    ledger: Ledger, profiles: dict[str, Profile], config: Config
) -> list[tuple[str, str]]:
    """Счёт собрал несколько поступлений за час и отправил их одной суммой."""
    limits = config.thresholds
    window = timedelta(minutes=limits.transit_minutes)
    links = []
    for outcome in ledger.transfers:
        if not ledger.is_large(outcome, config) or profiles[outcome.receiver].is_merchant:
            continue
        parts = [
            item for item in ledger.received_before(outcome.sender, outcome.time, window)
            if item.sender != outcome.receiver and not profiles[item.sender].is_payroll
        ]
        total = sum(item.amount for item in parts)
        if len(parts) > 1 and total * limits.transit_keep <= outcome.amount <= total:
            links += [(item.id, outcome.id) for item in parts]
    return links


class _Flow:
    """Связанные операции: откуда деньги вошли, через кого прошли и куда вышли."""

    def __init__(self, transfers: tuple[Transfer, ...], links: nx.DiGraph) -> None:
        by_id = {item.id: item for item in transfers}
        self.transfers = transfers
        self.before = {item.id: [by_id[i] for i in links.predecessors(item.id)] for item in transfers}
        self.after = {item.id: [by_id[i] for i in links.successors(item.id)] for item in transfers}
        self.first = [item for item in transfers if not self.before[item.id]]
        self.last = [item for item in transfers if not self.after[item.id]]
        self.entered = sum(item.amount for item in self.first)
        self.reached = sum(item.amount for item in self.last)
        self.span = text.duration(transfers[-1].time - transfers[0].time)

        self.middle = list(dict.fromkeys(item.receiver for item in transfers if self.after[item.id]))
        self.sources = [a for a in dict.fromkeys(item.sender for item in self.first) if a not in self.middle]
        self.ends = [a for a in dict.fromkeys(item.receiver for item in self.last) if a not in self.middle]
        self.parts = max(len(items) for items in self.after.values())
        self.is_split = self.parts > 1 and len(self.last) > 1 and len(self.ends) == 1

    @property
    def through(self) -> str:
        return text.plural(len(self.middle), "посредника", "посредников", "посредников")

    def passed_on(self, item: Transfer) -> float:
        """Какая доля поступления ушла дальше."""
        gained = sum(other.amount for other in self.transfers
                     if other.receiver == item.receiver and self.after[other.id] == self.after[item.id])
        return min(1.0, sum(other.amount for other in self.after[item.id]) / gained)


def _describe(flow: _Flow, config: Config) -> Scheme:
    if flow.is_split:
        kind, weight = SPLIT_MERGE, config.weights.split_merge
    else:
        steps = config.weights.chain
        kind, weight = CHAIN, steps[min(len(flow.middle), len(steps)) - 1]
    account_facts = _account_facts(flow)
    return Scheme(
        kind=kind,
        transfers=flow.transfers,
        amount=flow.entered,
        story=_story(flow),
        roles={account: role for account, (role, _) in account_facts.items()},
        transfer_signals={
            item.id: Signal(kind, weight, _transfer_reason(flow, item, step))
            for step, item in enumerate(flow.transfers, start=1)
        },
        account_signals={
            account: role_signal(kind, role, reason, config)
            for account, (role, reason) in account_facts.items()
        },
    )


def _story(flow: _Flow) -> str:
    arrived = f"дошло {text.money(flow.reached)} ({text.percent(flow.reached / flow.entered)})"
    if flow.is_split:
        parts = text.plural(flow.parts, "перевод", "перевода", "переводов")
        return (f"{text.money(flow.entered)} раздробили на {parts} и за {flow.span} "
                f"собрали на счёте {flow.ends[0]}: {arrived}.")
    route = " → ".join([", ".join(flow.sources), *flow.middle, ", ".join(flow.ends)])
    losses = [1 - flow.passed_on(item) for item in flow.transfers if flow.after[item.id]]
    low, high = text.percent(min(losses)), text.percent(max(losses))
    fee = low if low == high else f"{low.removesuffix('%')}–{high}"
    return (f"{text.money(flow.entered)} прошли через {flow.through} за {flow.span}: {route}. "
            f"На каждом шаге терялось {fee}, {arrived}.")


def _transfer_reason(flow: _Flow, item: Transfer, step: int) -> str:
    before = flow.before[item.id]
    if flow.is_split:
        if not before:
            parts = text.plural(flow.parts, "перевод", "перевода", "переводов")
            return f"Эту сумму раздробили на {parts} и собрали на одном счёте за {flow.span}"
        if flow.after[item.id]:
            return f"Часть раздробленной суммы: {text.money(flow.entered)} разошлись и снова сошлись за {flow.span}"
        return f"Части суммы {text.money(flow.entered)} снова сошлись на счёте {item.receiver}"
    if not before:
        return f"Начало цепочки: деньги прошли через {flow.through} за {flow.span}"
    gained = sum(other.amount for other in before)
    pause = text.after(item.time - max(other.time for other in before))
    share = text.percent(min(1.0, item.amount / gained))
    return (f"Звено {step} из {len(flow.transfers)} в цепочке: счёт получил {text.money(gained)} "
            f"и {pause} отправил дальше {share}")


def _account_facts(flow: _Flow) -> dict[str, tuple[str, str]]:
    """Роль каждого счёта и объяснение, в порядке движения денег."""
    facts: dict[str, tuple[str, str]] = {}
    fate = "раздробили и собрали на одном счёте" if flow.is_split else f"прошли через {flow.through}"
    for account in flow.sources:
        facts[account] = roles.SOURCE, (
            f"Отсюда ушли {text.money(flow.entered)}, которые {fate}. Владелец мог пострадать")
    for item in flow.transfers:
        after = flow.after[item.id]
        if after:
            pause = text.duration(max(other.time for other in after) - item.time)
            many = f" ({text.plural(len(after), 'перевод', 'перевода', 'переводов')})" if len(after) > 1 else ""
            facts.setdefault(item.receiver, (roles.SPLITTER if many else roles.MULE, (
                f"Получил {text.money(item.amount)} и за {pause} отправил дальше "
                f"{text.percent(flow.passed_on(item))}{many}")))
    for account in flow.ends:
        incoming = [item for item in flow.last if item.receiver == account]
        total = text.money(sum(item.amount for item in incoming))
        if len(incoming) > 1:
            facts[account] = roles.COLLECTOR, (
                f"Собрал {total} от {text.plural(len(incoming), 'счёта', 'счетов', 'счетов')}: "
                "это части одной суммы")
        else:
            facts[account] = roles.FINAL, f"Сюда пришли деньги после {flow.through}: {total}"
    return facts
