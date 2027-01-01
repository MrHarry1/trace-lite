"""Почему мелкие признаки весят мало: как часто они встречаются у честных операций и что меняет их вес.

Ночь, новый получатель, сумма у порога и новый счёт сами по себе ничего не доказывают. Сначала
считаем, у кого они бывают, потом меняем их вес и смотрим на список тревог.

    python -m research.weights
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from research.thresholds import DEMO, alarms
from trace_lite import analyze, load_transactions, text
from trace_lite.codes import NAMES, NEAR_LIMIT, NEW_ACCOUNT, NEW_RECIPIENT, NIGHT
from trace_lite.config import DEFAULT, HIGH, Config
from trace_lite.quality.metrics import TEST_MONTHS
from trace_lite.quality.synthetic import generate

SIGNS = (NIGHT, NEW_RECIPIENT, NEAR_LIMIT, NEW_ACCOUNT)  # веса этих признаков лежат в config.Weights
FACTORS = (0, 0.5, 1, 2, 3, 4)


def scaled(factor: float) -> Config:
    """Те же настройки, но веса мелких признаков умножены на factor."""
    weights = DEFAULT.weights
    return replace(DEFAULT, weights=replace(weights, **{sign: getattr(weights, sign) * factor for sign in SIGNS}))


def main() -> None:
    """Печатает, у кого бывают мелкие признаки и как список тревог зависит от их веса."""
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

    table = load_transactions(DEMO).transactions
    base = alarms(table)
    print(f"\n{'вес':<8}{'демо: добавилось':>18}{'пропало':>9}{'верны из 100 тревог':>22}{'найдено из 100':>16}")
    for factor in FACTORS:
        config = scaled(factor)
        found = alarms(table, config)
        right = total = 0
        for month in months:
            high = {item for item, one in analyze(month.transactions, config).transfers.items() if one.level == HIGH}
            right += len(high & month.suspicious.keys())
            total += len(high)
        print(f"{'×' + str(factor):<8}{len(found - base):>18}{len(base - found):>9}"
              f"{100 * right / total:>22.1f}{100 * right / groups[True]:>16.1f}")


if __name__ == "__main__":
    main()
