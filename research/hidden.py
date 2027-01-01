"""Как часто система находит спрятанную схему, если все параметры внутри границ.

То же, что страница «Испытание», только много раз подряд: для каждой из пяти схем берём 200 случайных
сочетаний параметров внутри границ и прячем их среди операций демо-файла.

    python -m research.hidden
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from functools import cache
from random import Random

from research.thresholds import DEMO
from trace_lite import Analysis, analyze, load_transactions, text
from trace_lite.codes import NAMES
from trace_lite.config import LEVEL_HIGH
from trace_lite.trial import plots, run

TRIES = 200


@cache
def demo() -> Analysis:
    """Анализ демо-файла: один на каждый процесс."""
    return analyze(load_transactions(DEMO).transactions)


def hide(job: tuple[str, int]) -> tuple[bool, bool, int, int]:
    """Одна случайная схема: найдена ли целиком, высокий ли риск, сколько рядом посторонних и сколько попало в дело."""
    kind, seed = job
    plot, random = plots(demo())[kind], Random(f"{kind} {seed}")
    values = {name: random.choice([value for value in knob.values if knob.fits(value)])
              for name, knob in plot.knobs.items()}
    outcome = run(demo(), plot, values, seed)
    is_high = outcome.found is not None and outcome.found.score >= LEVEL_HIGH
    return outcome.is_whole, is_high, len(outcome.strangers), outcome.mixed_in


def main() -> None:
    """Печатает результат по каждой схеме и общий итог."""
    jobs = [(kind, seed) for kind in plots(demo()) for seed in range(TRIES)]
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(hide, jobs, chunksize=20))
    print(f"{'':<24}{'спрятали':>10}{'целиком':>10}{'высокий риск':>15}{'посторонних':>14}{'попало в дело':>16}")
    for kind in [*plots(demo()), None]:
        mine = [result for (name, _), result in zip(jobs, results, strict=True) if kind in (name, None)]
        whole, high, strangers, mixed_in = (sum(column) for column in zip(*mine, strict=True))
        print(f"{NAMES.get(kind, 'Всего'):<24}{text.number(len(mine)):>10}{whole:>10}{high:>15}"
              f"{text.number(strangers):>14}{mixed_in:>16}")


if __name__ == "__main__":
    main()
