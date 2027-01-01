"""Почему мелкие признаки весят мало, а схемы много, и насколько от этих весов зависит список тревог.

Ночь, новый получатель, сумма у порога и новый счёт сами по себе ничего не доказывают. Сначала
считаем, у кого они бывают, потом меняем их вес и смотрим на список. Затем то же самое со схемами:
даём всем один общий вес.

    python -m research.weights
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from research.thresholds import DEMO, alarms
from trace_lite import analyze, load_transactions, text
from trace_lite.codes import (
    CHAIN,
    FAN_IN,
    NAMES,
    NEAR_LIMIT,
    NEW_ACCOUNT,
    NEW_RECIPIENT,
    NIGHT,
    NIGHT_BURST,
    RING,
    SPLIT_MERGE,
    STRUCTURING,
)
from trace_lite.config import DEFAULT, Config
from trace_lite.quality.metrics import TEST_MONTHS
from trace_lite.quality.synthetic import Labelled, generate

SIGNS = (NIGHT, NEW_RECIPIENT, NEAR_LIMIT, NEW_ACCOUNT)  # веса этих признаков лежат в config.Weights
FACTORS = (0, 0.5, 1, 2, 3, 4)
SCHEMES = (CHAIN, SPLIT_MERGE, RING, FAN_IN, STRUCTURING, NIGHT_BURST)  # схемы, которых хватает для высокого риска
SCHEME_WEIGHTS = (0.60, 0.70, 0.75, 0.80, 0.90, 0.95)


def scaled(factor: float) -> Config:
    """Те же настройки, но веса мелких признаков умножены на factor."""
    weights = DEFAULT.weights
    return replace(DEFAULT, weights=replace(weights, **{sign: getattr(weights, sign) * factor for sign in SIGNS}))


def same_for_schemes(weight: float) -> Config:
    """Те же настройки, но у всех схем один общий вес."""
    chain = (weight,) * len(DEFAULT.weights.chain)
    return replace(DEFAULT, weights=replace(DEFAULT.weights, **{**dict.fromkeys(SCHEMES, weight), CHAIN: chain}))


def compare(title: str, configs: dict[str, Config], months: list[Labelled]) -> None:
    """Печатает, как с другими весами меняется список в демо-файле и качество на месяцах с ответами."""
    table = load_transactions(DEMO).transactions
    base, suspicious = alarms(table), sum(len(month.suspicious) for month in months)
    print(f"\n{title:<14}{'демо: добавилось':>18}{'пропало':>9}{'верны из 100 тревог':>22}{'найдено из 100':>16}")
    for name, config in configs.items():
        found, right, total = alarms(table, config), 0, 0
        for month in months:
            high = alarms(month.transactions, config)
            right += len(high & month.suspicious.keys())
            total += len(high)
        print(f"{name:<14}{len(found - base):>18}{len(base - found):>9}"
              f"{100 * right / total:>22.1f}{100 * right / suspicious:>16.1f}")


def main() -> None:
    """Печатает, у кого бывают мелкие признаки и как список тревог зависит от веса признаков и схем."""
    months = [generate(seed) for seed in TEST_MONTHS]
    groups: Counter[bool] = Counter()
    met: Counter[tuple[str, bool]] = Counter()
    alone: Counter[tuple[str, bool]] = Counter()
    for month in months:
        for item, found in analyze(month.transactions).transfers.items():
            is_bad = item in month.suspicious
            groups[is_bad] += 1
            codes = {signal.code for signal in found.signals}
            for sign in codes & {*SIGNS}:
                met[sign, is_bad] += 1
                alone[sign, is_bad] += len(codes) == 1
    print(f"{'признак':<20}{'у честных':>12}{'у подозрительных':>19}{'без других':>13}{'из них подозрительны':>23}")
    for sign in SIGNS:
        honest, bad = (text.percent(met[sign, is_bad] / groups[is_bad]) for is_bad in (False, True))
        both = alone[sign, False] + alone[sign, True]
        print(f"{NAMES[sign]:<20}{honest:>12}{bad:>19}{both:>13}{alone[sign, True]:>23}")

    compare("мелкие ×", {f"{factor:g}": scaled(factor) for factor in FACTORS}, months)
    compare("все схемы", {f"{weight:.2f}": same_for_schemes(weight) for weight in SCHEME_WEIGHTS}, months)


if __name__ == "__main__":
    main()
