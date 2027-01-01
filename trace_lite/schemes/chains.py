"""Цепочки посредников: деньги пришли на счёт и почти полностью ушли дальше за час.

Связи «получил и отправил дальше» находит links, здесь они собираются в цепочки. Если сумму
разделили на части, а части сошлись на одном счёте, это отдельная схема «раздробили и собрали»
(наш собственный признак).
"""

from __future__ import annotations

from collections.abc import Sequence

import networkx as nx

from trace_lite import roles, text
from trace_lite.codes import CHAIN, SPLIT_MERGE
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme, by_time, role_signal
from trace_lite.schemes.links import find_links
from trace_lite.scoring import Signal


def find_chains(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Все цепочки и дробления файла."""
    links = nx.DiGraph()
    for link in find_links(ledger, profiles, config):
        links.add_edge(link.income, link.outcome, is_sure=link.is_sure)
    flows = [
        _Flow(by_time(ledger.by_id[item] for item in ids), links)
        for ids in nx.weakly_connected_components(links)
    ]
    return [_describe(flow, config) for flow in flows]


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

        # Операции, у которых есть хотя бы одна надёжная связь. Остальные лишь подошли по сумме.
        self.sure = {
            item.id for item in transfers
            if any(is_sure for *_, is_sure in (*links.in_edges(item.id, data="is_sure"),
                                               *links.out_edges(item.id, data="is_sure")))
        }
        self.sure_accounts = {account for item in transfers if item.id in self.sure
                              for account in (item.sender, item.receiver)}

    @property
    def through(self) -> str:
        return text.plural(len(self.middle), "посредника", "посредников", "посредников")

    def gained_with(self, item: Transfer) -> list[Transfer]:
        """Поступления, которые ушли дальше вместе с этим: чаще всего оно одно."""
        return [other for other in self.transfers
                if other.receiver == item.receiver and self.after[other.id] == self.after[item.id]]

    def passed_on(self, item: Transfer) -> float:
        """Какая доля поступления ушла дальше."""
        gained = sum(other.amount for other in self.gained_with(item))
        return min(1.0, sum(other.amount for other in self.after[item.id]) / gained)


def _describe(flow: _Flow, config: Config) -> Scheme:
    if flow.is_split:
        kind, weight = SPLIT_MERGE, config.weights.split_merge
    else:
        steps = config.weights.chain
        kind, weight = CHAIN, steps[min(len(flow.middle), len(steps)) - 1]
    possible = config.weights.chain_possible
    account_facts = _account_facts(flow)
    return Scheme(
        kind=kind,
        transfers=flow.transfers,
        sources=tuple(flow.first),
        story=_story(flow),
        roles={account: role for account, (role, _) in account_facts.items()},
        transfer_signals={
            item.id: Signal(kind, weight if item.id in flow.sure else possible, _transfer_reason(flow, item, step))
            for step, item in enumerate(flow.transfers, start=1)
        },
        account_signals={
            account: role_signal(kind, role, reason, config) if account in flow.sure_accounts
            else Signal(kind, possible, reason, is_supporting=True)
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
    guess = "" if len(flow.sure) == len(flow.transfers) else (
        " У посредника в тот же час много других переводов, поэтому состав частей предположительный.")
    return (f"{text.money(flow.entered)} прошли через {flow.through} за {flow.span}: {route}. "
            f"На каждом шаге терялось {fee}, {arrived}.{guess}")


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
    parts = max(len(flow.after[other.id]) for other in before)
    part = f", это одна из {text.plural(parts, 'части', 'частей', 'частей')}" if parts > 1 else ""
    return (f"Звено {step} из {len(flow.transfers)} в цепочке: счёт получил {text.money(gained)} "
            f"и {pause} отправил дальше {share}{part}")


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
            gained = flow.gained_with(item)
            pause = text.duration(max(other.time for other in after) - item.time)
            facts.setdefault(item.receiver, (roles.SPLITTER if len(after) > 1 else roles.MULE, (
                f"Получил {text.money(sum(other.amount for other in gained))}{_count(gained)} и за {pause} "
                f"отправил дальше {text.percent(flow.passed_on(item))}{_count(after)}")))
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


def _count(items: Sequence[Transfer]) -> str:
    """Число переводов в скобках, если их больше одного."""
    return f" ({text.plural(len(items), 'перевод', 'перевода', 'переводов')})" if len(items) > 1 else ""
