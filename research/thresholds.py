"""Почему пороги стоят именно здесь: фон демо-файла и проверка сдвигом.

Сначала измеряем обычные счета и найденные схемы. Потом сдвигаем пороги по одному и смотрим,
как изменился список тревог. Если сдвиг ничего не меняет, порог стоит в пустом промежутке
между обычным и подозрительным и не подогнан под отдельные строки файла.

    python -m research.thresholds
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

import pandas as pd

from trace_lite import Analysis, analyze, load_transactions, text
from trace_lite.codes import (
    AMOUNT,
    CHAIN,
    COLLECTION,
    FAN_IN,
    NIGHT_BURST,
    RING,
    SPLIT_MERGE,
    STRUCTURING,
)
from trace_lite.config import DEFAULT, HIGH, Config
from trace_lite.schemes.structuring import limit_above

DEMO = Path(__file__).resolve().parent.parent / "data" / "transactions.csv"

SHIFTS: dict[str, tuple[float, ...]] = {
    "large_vs_median": (3, 4, 7, 10),
    "large_always": (60_000, 200_000),
    "own_history_min": (2, 4, 5),
    "transit_minutes": (40, 90, 180),
    "transit_keep": (0.6, 0.7, 0.9),
    "transit_part": (0.02, 0.1),
    "transit_strangers": (0.1, 0.3, 0.5),
    "ring_hours": (6, 12, 48, 72),
    "ring_keep": (0.7, 0.8, 0.95),
    "ring_max_steps": (4, 5, 7),
    "fan_in_hours": (24, 36, 72, 96),
    "fan_in_senders": (4, 6, 8),
    "cash_out_hours": (12, 48, 72),
    "cash_out_share": (0.5, 0.6, 0.9),
    "cash_out_begun": (0.3, 0.4, 0.6),
    "cash_out_part": (0.02, 0.1),
    "near_limit_share": (0.01, 0.02, 0.05),
    "series_hours": (12, 48, 72),
    "series_min": (2, 4),
    "burst_gap_minutes": (5, 30, 60),
    "night_burst_min": (2, 4),
    "day_burst_min": (3, 5),
    "night_purchases_min": (3, 5),
    "max_speed_kmh": (500, 700, 1200),
    "min_distance_km": (50, 200, 300),
    "new_account_days": (15, 60),
    "merchant_payers": (5, 6, 10, 12),
    "merchant_days": (3, 4, 7, 10),
    "payroll_receivers": (5, 6, 10, 12),
    "payroll_hours": (1, 4),
}


def background(analysis: Analysis) -> list[tuple[str, str]]:
    """Измеренные границы обычного поведения и найденных схем."""
    by_kind = {kind: [scheme for scheme in analysis.schemes if scheme.kind == kind]
               for kind in (CHAIN, RING, NIGHT_BURST, STRUCTURING)}
    in_schemes = {item for scheme in analysis.schemes if scheme.kind != AMOUNT for item in scheme.transfer_ids}
    ratios = [item.amount / analysis.features.usual(item).amount for item in analysis.ledger.transfers
              if item.id not in in_schemes and not analysis.profiles[item.receiver].is_merchant
              and item.id not in analysis.profiles[item.sender].payroll]
    border = DEFAULT.thresholds.amount_steps[3]
    pauses = {kind: [later.time - earlier.time for scheme in schemes for earlier, later in pairwise(scheme.transfers)]
              for kind, schemes in by_kind.items()}
    kept = {kind: [later.amount / earlier.amount for scheme in schemes
                   for earlier, later in pairwise(scheme.transfers)] for kind, schemes in by_kind.items()}
    below = [1 - item.amount / limit_above(item.amount, DEFAULT)
             for scheme in by_kind[STRUCTURING] for item in scheme.transfers]
    return [
        ("Перевод вне схем: сумма выше обычной, до границы", text.times(max(r for r in ratios if r < border))),
        ("Перевод вне схем: сумма выше обычной, после границы", text.times(min(r for r in ratios if r >= border))),
        ("Плательщиков за двое суток у обычного счёта, не больше", str(_payers(analysis))),
        ("Пауза посредника в цепочке, не больше", text.duration(max(pauses[CHAIN]))),
        ("Посредник отправил дальше, не меньше", text.percent(min(kept[CHAIN]))),
        ("Пауза в круге, не больше", text.duration(max(pauses[RING]))),
        ("Пауза в ночной серии, не больше", text.duration(max(pauses[NIGHT_BURST]))),
        ("Суммы серий ниже порога на", f"{100 * min(below):.1f}–{100 * max(below):.1f}%".replace(".", ",")),
    ]


def _payers(analysis: Analysis) -> int:
    """Наибольшее число плательщиков за окно сбора у счетов без схем сбора."""
    window = timedelta(hours=DEFAULT.thresholds.fan_in_hours)
    gathered = {account for scheme in analysis.schemes if scheme.kind in (FAN_IN, COLLECTION, SPLIT_MERGE)
                for account in scheme.roles}
    return max(
        len({other.sender for other in incoming if timedelta(0) <= other.time - item.time <= window})
        for account, incoming in analysis.ledger.incoming.items()
        if account not in gathered and not analysis.profiles[account].is_merchant
        for item in incoming)


def alarms(table: pd.DataFrame, config: Config = DEFAULT) -> set[str]:
    """Операции с высоким риском при заданных настройках."""
    return {item for item, found in analyze(table, config).transfers.items() if found.level == HIGH}


def main() -> None:
    """Печатает фон, а затем сколько операций добавилось и пропало после каждого сдвига."""
    table = load_transactions(DEMO).transactions
    for name, value in background(analyze(table)):
        print(f"{name:<60}{value.replace(text.NBSP, ' '):>12}")
    base = alarms(table)
    print(f"\nОпераций с оценкой 70 и выше: {len(base)}\n")
    changed = 0
    print(f"{'порог':<20}{'сейчас':>8}{'проверили':>12}{'добавилось':>12}{'пропало':>9}")
    for name, values in SHIFTS.items():
        for value in values:
            shifted = replace(DEFAULT, thresholds=replace(DEFAULT.thresholds, **{name: value}))
            found = alarms(table, shifted)
            changed += found != base
            print(f"{name:<20}{getattr(DEFAULT.thresholds, name):>8}{value:>12}"
                  f"{len(found - base):>12}{len(base - found):>9}")
    print(f"\nСдвигов: {sum(map(len, SHIFTS.values()))}, список изменился: {changed}")


if __name__ == "__main__":
    main()
