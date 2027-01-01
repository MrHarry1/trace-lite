"""План проверки: сколько дел успеет аналитик и какую часть денег они закрывают.

Оценки план не меняет. Он отвечает на другой вопрос: с чего начать, если времени меньше,
чем работы. Время считается по операциям, а не по делам: дело из двенадцати переводов
не должно выглядеть таким же быстрым, как дело из одного.

Дела могут пересекаться: серия ниже порога бывает частью цепочки. Общую операцию аналитик
проверит один раз, и общие деньги в сумму плана тоже входят один раз.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta

import networkx as nx

from trace_lite.analysis import Analysis
from trace_lite.config import LEVEL_HIGH
from trace_lite.schemes.base import Scheme

BY_RISK = "По риску"
BY_MONEY = "По сумме"
BY_RETURN = "По отдаче"


@dataclass(frozen=True)
class Task:
    """Дело, которое надо проверить, и его оценка."""

    case: Scheme
    score: int

    @property
    def expected(self) -> float:
        """Отдача от одной проверки: сумма с поправкой на риск, делённая на число операций."""
        return self.case.amount * self.score / 100 / len(self.case.transfers)


# По какому числу сравнивать дела. Чем оно больше, тем раньше дело в очереди.
ORDERS = {
    BY_RISK: lambda task: (task.score, task.case.amount),
    BY_MONEY: lambda task: (task.case.amount, task.score),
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
    order: str = BY_RISK, border: int = LEVEL_HIGH, checked: Collection[str] = (),
) -> Plan:
    """Расставляет дела с оценкой от border и считает, сколько времени уйдёт на каждое. Проверенные не берёт."""
    scored = (Task(scheme, analysis.riskiest(scheme).score) for scheme in analysis.schemes if scheme.id not in checked)
    tasks = sorted((task for task in scored if task.score >= border), key=ORDERS[order], reverse=True)
    steps: list[Step] = []
    seen: set[str] = set()
    amount = 0.0
    for task, money in zip(tasks, _new_money([task.case for task in tasks]), strict=True):
        fresh = task.case.transfer_ids - seen
        seen |= fresh
        amount += money
        steps.append(Step(task, len(fresh), len(seen) * per_operation, amount))
    return Plan(steps, available)


def _new_money(cases: Sequence[Scheme]) -> Iterator[float]:
    """Сколько денег каждое дело добавляет к уже проверенным.

    Дела с общими операциями двигают одни и те же деньги. Вместе они стоят столько, сколько
    вошло в них снаружи, в каком бы порядке их ни проверяли.
    """
    links = nx.Graph()
    for number, case in enumerate(cases):
        links.add_edges_from((number, item) for item in case.transfers)
    left: dict[int, list[float]] = {}  # у связанных дел общий остаток
    for together in nx.connected_components(links):
        numbers = [number for number in together if isinstance(number, int)]
        inside = {item for number in numbers for item in {*cases[number].transfers} - {*cases[number].sources}}
        entered = {item for number in numbers for item in cases[number].sources} - inside
        left |= dict.fromkeys(numbers, [sum(item.amount for item in entered)])
    for number, case in enumerate(cases):
        money = min(case.amount, left[number][0])
        left[number][0] -= money
        yield money
