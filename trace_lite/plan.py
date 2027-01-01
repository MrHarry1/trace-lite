"""План проверки: сколько дел успеет аналитик и какую часть денег они закрывают.

Оценки план не меняет. Он отвечает на другой вопрос: с чего начать, если времени меньше,
чем работы. Время считается по операциям, а не по делам: дело из двенадцати переводов
не должно выглядеть таким же быстрым, как дело из одного.

Дела могут пересекаться: серия ниже порога бывает частью цепочки. Общую операцию аналитик
проверит один раз, и общие деньги в сумму плана тоже входят один раз.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta

import networkx as nx

from trace_lite.analysis import Analysis
from trace_lite.config import LEVEL_HIGH
from trace_lite.ledger import Transfer
from trace_lite.schemes.base import Scheme

BY_RISK = "По риску"
BY_MONEY = "По сумме"
BY_RETURN = "По отдаче"
SINGLE = "Отдельная операция"


@dataclass(frozen=True)
class Task:
    """Что проверить: дело или операция, которая ни в одно дело не вошла."""

    name: str
    story: str
    amount: float
    score: int
    transfers: tuple[Transfer, ...]
    sources: tuple[Transfer, ...]  # операции, которыми деньги вошли в дело
    scheme: Scheme | None = None

    @property
    def id(self) -> str:
        return self.scheme.id if self.scheme else self.transfers[0].id

    @property
    def expected(self) -> float:
        """Отдача от одной проверки: сумма с поправкой на риск, делённая на число операций."""
        return self.amount * self.score / 100 / len(self.transfers)


# По какому числу сравнивать дела. Чем оно больше, тем раньше дело в очереди.
ORDERS = {
    BY_RISK: lambda task: (task.score, task.amount),
    BY_MONEY: lambda task: (task.amount, task.score),
    BY_RETURN: lambda task: (task.expected, task.score),
}


@dataclass(frozen=True)
class Step:
    """Место дела в очереди и итог к концу его проверки."""

    task: Task
    operations: int  # операция из двух дел проверяется один раз
    spent: timedelta  # времени с начала работы
    amount: float  # денег проверено с начала работы, общие деньги двух дел считаются один раз


@dataclass(frozen=True)
class Plan:
    """Очередь дел и граница, до которой хватает времени."""

    steps: Sequence[Step]
    available: timedelta

    @property
    def done(self) -> Sequence[Step]:
        """Дела, на которые времени хватает. Идём по порядку и не перескакиваем."""
        return [step for step in self.steps if step.spent <= self.available]

    @property
    def later(self) -> Sequence[Step]:
        """Дела, которые придётся отложить."""
        return self.steps[len(self.done):]

    @property
    def spent(self) -> timedelta:
        """Сколько времени уйдёт на дела, которые помещаются."""
        return self.done[-1].spent if self.done else timedelta()

    @property
    def needed(self) -> timedelta:
        """Сколько времени нужно на все дела."""
        return self.steps[-1].spent if self.steps else timedelta()

    @property
    def covered(self) -> float:
        """Сумма дел, которые помещаются."""
        return self.done[-1].amount if self.done else 0.0

    @property
    def amount(self) -> float:
        """Сумма всех дел."""
        return self.steps[-1].amount if self.steps else 0.0

    @property
    def share(self) -> float:
        """Какую долю денег закрывает план."""
        return self.covered / self.amount if self.amount else 0.0

    @property
    def confidence(self) -> float:
        """Средняя оценка дел, которые помещаются: насколько система в них уверена."""
        return sum(step.task.score for step in self.done) / max(1, len(self.done))


def build_plan(
    analysis: Analysis, available: timedelta, per_operation: timedelta,
    order: str = BY_RISK, border: int = LEVEL_HIGH,
) -> Plan:
    """Расставляет дела с оценкой от border и считает, сколько времени уйдёт на каждое."""
    tasks = sorted(_tasks(analysis, border), key=ORDERS[order], reverse=True)
    steps: list[Step] = []
    seen: set[str] = set()
    amount = 0.0
    for task, money in zip(tasks, _new_money(tasks), strict=True):
        fresh = {item.id for item in task.transfers} - seen
        seen |= fresh
        amount += money
        steps.append(Step(task, len(fresh), len(seen) * per_operation, amount))
    return Plan(steps, available)


def _new_money(tasks: Sequence[Task]) -> Iterator[float]:
    """Сколько денег каждое дело добавляет к уже проверенным.

    Дела с общими операциями двигают одни и те же деньги. Вместе они стоят столько, сколько
    вошло в них снаружи, в каком бы порядке их ни проверяли.
    """
    links = nx.Graph()
    for number, task in enumerate(tasks):
        links.add_edges_from((number, item) for item in task.transfers)
    left: dict[int, list[float]] = {}  # у связанных дел общий остаток
    for together in nx.connected_components(links):
        numbers = [number for number in together if isinstance(number, int)]
        inside = {item for number in numbers for item in {*tasks[number].transfers} - {*tasks[number].sources}}
        entered = {item for number in numbers for item in tasks[number].sources} - inside
        left |= dict.fromkeys(numbers, [sum(item.amount for item in entered)])
    for number, task in enumerate(tasks):
        money = min(task.amount, left[number][0])
        left[number][0] -= money
        yield money


def _tasks(analysis: Analysis, border: int) -> list[Task]:
    inside = {item for scheme in analysis.schemes for item in scheme.transfer_ids}
    cases = [
        Task(scheme.name, scheme.story, scheme.amount, analysis.riskiest(scheme).score, scheme.transfers,
             scheme.sources, scheme)
        for scheme in analysis.schemes
    ]
    singles = [
        Task(SINGLE, f"{item.sender} → {item.receiver}: {'; '.join(found.reasons)}", item.amount, found.score,
             (item,), (item,))
        for item in analysis.ledger.transfers
        if item.id not in inside and (found := analysis.transfers[item.id]).score >= border
    ]
    return [task for task in [*cases, *singles] if task.score >= border]
