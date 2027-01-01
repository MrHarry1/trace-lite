"""Граф переводов: счета в узлах, переводы в стрелках, и расположение узлов для рисунка."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from math import cos, pi, sin

import networkx as nx

from trace_lite import roles
from trace_lite.analysis import Analysis
from trace_lite.codes import RING
from trace_lite.config import HIGH
from trace_lite.ledger import Transfer
from trace_lite.schemes.base import Scheme

SEED = 7  # рисунок одного и того же файла всегда одинаковый
COLUMN_LIMIT = 14  # больше счетов в одном столбце не читаются
NETWORK_LIMIT = 400
ROOMY = 4  # столбец длиннее рисуем тесно, поэтому короткие столбцы рядом с ним раздвигаем

Positions = dict[str, tuple[float, float]]


@dataclass(frozen=True)
class View:
    """Часть графа, готовая к рисованию."""

    graph: nx.DiGraph  # на рёбрах: transfers, amount, score
    positions: Positions
    hidden: int = 0  # сколько счетов не поместилось


@dataclass(frozen=True)
class Group:
    """Группа счетов, которые связаны рискованными переводами теснее, чем с остальными."""

    number: int
    accounts: list[str]
    transfers: list[Transfer]
    schemes: list[Scheme]

    @property
    def amount(self) -> float:
        return sum(item.amount for item in self.transfers)


def transfer_graph(analysis: Analysis, transfers: Iterable[Transfer]) -> nx.DiGraph:
    """Направленный граф. Несколько переводов между двумя счетами дают одну стрелку."""
    graph = nx.DiGraph()
    for item in transfers:
        if not graph.has_edge(item.sender, item.receiver):
            graph.add_edge(item.sender, item.receiver, transfers=[], amount=0.0, score=0)
        edge = graph.edges[item.sender, item.receiver]
        edge["transfers"].append(item)
        edge["amount"] += item.amount
        edge["score"] = max(edge["score"], analysis.transfers[item.id].score)
    return graph


# --- Одна схема --------------------------------------------------------------------------------


def scheme_view(analysis: Analysis, scheme: Scheme) -> View:
    """Схема слева направо, по ходу денег. Круг рисуем кругом."""
    graph = transfer_graph(analysis, scheme.transfers)
    if scheme.kind == RING:
        return View(graph, _circle([item.sender for item in scheme.transfers]))
    return View(graph, _in_columns(graph, _by_money_flow(scheme.transfers)))


# --- Счёт и его соседи -------------------------------------------------------------------------


def account_view(analysis: Analysis, account: str, steps: int = 1, with_shops: bool = False) -> View:
    """Счёт в центре: слева те, кто платил ему, справа те, кому платил он, на 1–2 шага.

    Если сосед и платил, и получал, идём от него в обе стороны: иначе половина его связей потеряется.
    """
    column, ways = {account: 0}, {account: {-1, 1}}
    hidden: set[str] = set()
    for step in range(1, steps + 1):
        found: dict[int, dict[str, float]] = {-1: defaultdict(float), 1: defaultdict(float)}
        next_ways: dict[str, set[int]] = defaultdict(set)
        for name, place in column.items():
            if abs(place) != step - 1 or (step > 1 and analysis.roles[name] == roles.MERCHANT):
                continue  # через магазин связаны все со всеми, такой шаг ничего не объясняет
            for way in ways[name]:
                for other, item in _neighbours(analysis, name, way):
                    if with_shops or analysis.roles[other] != roles.MERCHANT:
                        found[way if step == 1 else place][other] += item.amount
                        next_ways[other].add(way)
        for side, amounts in found.items():
            ranked = sorted(amounts.keys() - column.keys(),
                            key=lambda name: (-analysis.accounts[name].score, -amounts[name], name))
            column.update(dict.fromkeys(ranked[:COLUMN_LIMIT], side * step))
            hidden.update(ranked[COLUMN_LIMIT:])
        ways = next_ways
    transfers = [  # между дальними столбцами показываем только риск, иначе рисунок не прочитать
        item for item in analysis.ledger.transfers
        if item.sender in column and item.receiver in column
        and (abs(column[item.sender] - column[item.receiver]) == 1 or analysis.transfers[item.id].level == HIGH)
    ]
    graph = transfer_graph(analysis, transfers)
    graph.add_nodes_from(column)
    return View(graph, _in_columns(graph, column), len(hidden - column.keys()))


def _neighbours(analysis: Analysis, account: str, side: int) -> list[tuple[str, Transfer]]:
    """Плательщики счёта (side = -1) или получатели его денег (side = 1)."""
    if side < 0:
        return [(item.sender, item) for item in analysis.ledger.incoming.get(account, [])]
    return [(item.receiver, item) for item in analysis.ledger.outgoing.get(account, [])]


# --- Вся сеть ----------------------------------------------------------------------------------


def risk_groups(analysis: Analysis) -> list[Group]:
    """Делит рискованные переводы на группы счетов методом Лувена."""
    risky = [item for item in analysis.ledger.transfers if analysis.transfers[item.id].level == HIGH]
    if not risky:
        return []
    links = transfer_graph(analysis, risky).to_undirected()
    communities = nx.community.louvain_communities(links, weight=None, seed=SEED)
    ordered = sorted((sorted(accounts) for accounts in communities), key=lambda names: (-len(names), names))
    groups = []
    for number, accounts in enumerate(ordered, start=1):
        inside = set(accounts)
        groups.append(Group(
            number=number,
            accounts=accounts,
            transfers=[item for item in risky if item.sender in inside and item.receiver in inside],
            schemes=[
                scheme for scheme in analysis.schemes
                if analysis.riskiest(scheme).level == HIGH and len(inside & scheme.roles.keys()) * 2 > len(scheme.roles)
            ],
        ))
    return groups


def group_view(analysis: Analysis, group: Group) -> View:
    """Одна группа слева направо, по ходу денег."""
    graph = transfer_graph(analysis, group.transfers)
    return View(graph, _in_columns(graph, _by_money_flow(group.transfers)))


def network_view(analysis: Analysis) -> View:
    """Все переводы файла. В большом файле остаются счета с самой высокой оценкой."""
    table = analysis.account_table
    kept = set(table["account"].head(NETWORK_LIMIT))
    graph = transfer_graph(analysis, (
        item for item in analysis.ledger.transfers if item.sender in kept and item.receiver in kept))
    layout = nx.spring_layout(graph.to_undirected(), seed=SEED, k=0.45, iterations=80, weight=None)
    positions = {name: (float(x), float(y)) for name, (x, y) in layout.items()}
    return View(graph, positions, len(table) - len(positions))


# --- Расположение узлов ------------------------------------------------------------------------


def _circle(accounts: list[str]) -> Positions:
    """По кругу, по часовой стрелке, начиная сверху."""
    turn = 2 * pi / len(accounts)
    return {name: (sin(turn * index), cos(turn * index)) for index, name in enumerate(accounts)}


def _by_money_flow(transfers: Iterable[Transfer]) -> dict[str, int]:
    """Номер столбца счёта: получатель правее отправителя, если это не возврат денег назад."""
    flow = nx.DiGraph()
    for item in transfers:
        flow.add_nodes_from((item.sender, item.receiver))
        if not nx.has_path(flow, item.receiver, item.sender):
            flow.add_edge(item.sender, item.receiver)
    column = {
        name: place for place, names in enumerate(nx.topological_generations(flow)) for name in names
    }
    for name in flow:  # кто только отправляет, стоит рядом со своим получателем
        if flow.out_degree(name) and not flow.in_degree(name):
            column[name] = min(column[other] for other in flow.successors(name)) - 1
    return column


def _in_columns(graph: nx.DiGraph, column: dict[str, int]) -> Positions:
    """Столбцы слева направо. Внутри столбца счёт стоит напротив своих соседей."""
    columns: dict[int, list[str]] = defaultdict(list)
    for name, place in column.items():
        columns[place].append(name)
    tallest = max(map(len, columns.values()))
    height = {
        name: _spread(index, len(names), tallest) for names in columns.values() for index, name in enumerate(names)}
    for _ in range(4):
        for names in columns.values():
            names.sort(key=lambda name: (-_average_height(graph, name, height), name))
            for index, name in enumerate(names):
                height[name] = _spread(index, len(names), tallest)
    return {name: (float(place), height[name]) for name, place in column.items()}


def _spread(index: int, count: int, tallest: int) -> float:
    """Высота в столбце, середина столбца в нуле. Счета стоят через единицу, рядом с длинным столбцом до двух."""
    step = min(2.0, (tallest - 1) / (count - 1)) if tallest > ROOMY and count > 1 else 1.0
    return ((count - 1) / 2 - index) * step


def _average_height(graph: nx.DiGraph, name: str, height: dict[str, float]) -> float:
    around = [height[other] for other in nx.all_neighbors(graph, name)] if name in graph else []
    return sum(around) / len(around) if around else height[name]
