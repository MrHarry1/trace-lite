"""Что делать, если у посредника в тот же час есть посторонние переводы.

Берём месяцы 101–120, добавляем каждому посреднику от одного до трёх посторонних переводов и сравниваем
два способа искать продолжение суммы. Первый складывает все переводы часа, так система работала на онлайн-этапе.
Второй подбирает части, которые вместе ближе всего к поступлению (trace_lite/schemes/links.py).

    python -m research.strangers
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from trace_lite import text
from trace_lite.codes import CHAIN, SPLIT_MERGE
from trace_lite.config import DEFAULT
from trace_lite.ledger import Ledger
from trace_lite.profiles import Profile, build_profiles
from trace_lite.quality import generate
from trace_lite.quality.metrics import TEST_MONTHS
from trace_lite.quality.synthetic import STRANGER
from trace_lite.schemes.links import find_links

LIMITS = DEFAULT.thresholds
HOUR = timedelta(minutes=LIMITS.transit_minutes)


def everything_together(ledger: Ledger, profiles: dict[str, Profile]) -> set[str]:
    """Прежний способ: если сумма не ушла целиком, складываем все переводы часа подряд."""
    linked: set[str] = set()
    moving: set[str] = set()
    for income in ledger.transfers:
        is_worth_following = ledger.is_large(income, DEFAULT) or income.id in moving
        if not is_worth_following or income.id in profiles[income.sender].payroll:
            continue
        spent = [item for item in ledger.sent_after(income, HOUR)
                 if item.receiver != income.sender and not profiles[item.receiver].is_merchant]
        needed = income.amount * LIMITS.transit_keep
        whole = next((item for item in spent if needed <= item.amount <= income.amount), None)
        parts = [whole] if whole else [item for item in spent if item.amount < needed]
        if parts and needed <= sum(item.amount for item in parts) <= income.amount:
            linked |= {income.id, *(item.id for item in parts)}
            moving.update(item.id for item in parts)
    for outcome in ledger.transfers:
        if not ledger.is_large(outcome, DEFAULT) or profiles[outcome.receiver].is_merchant:
            continue
        parts = [item for item in ledger.received_before(outcome, HOUR)
                 if item.sender != outcome.receiver and item.id not in profiles[item.sender].payroll]
        total = sum(item.amount for item in parts)
        if len(parts) > 1 and total * LIMITS.transit_keep <= outcome.amount <= total:
            linked |= {outcome.id, *(item.id for item in parts)}
    return linked


def chosen_parts(ledger: Ledger, profiles: dict[str, Profile]) -> set[str]:
    """Нынешний способ: каждой сумме ищем одно самое близкое объяснение."""
    return {item for link in find_links(ledger, profiles, DEFAULT) for item in (link.income, link.outcome)}


def main() -> None:
    """Печатает, сколько операций схем связано в цепочки и сколько посторонних попало туда по ошибке."""
    methods = {"Складывать все переводы часа": everything_together, "Подбирать части": chosen_parts}
    found, wrong, total = Counter(), Counter(), Counter()
    for seed in TEST_MONTHS:
        month = generate(seed, crowded=True)
        ledger = Ledger(month.transactions)
        profiles = build_profiles(ledger, LIMITS)
        real = {item for item, kind in month.suspicious.items() if kind in (CHAIN, SPLIT_MERGE)}
        strangers = {item for item, note in month.tricky.items() if note == STRANGER}
        total += Counter(real=len(real), strangers=len(strangers))
        for name, method in methods.items():
            linked = method(ledger, profiles)
            found[name] += len(linked & real)
            wrong[name] += len(linked & strangers)
    print(f"Операций в цепочках и дроблениях: {total['real']}, посторонних переводов рядом: {total['strangers']}\n")
    print(f"{'':<32}{'найдено':>10}{'лишних':>10}")
    for name in methods:
        print(f"{name:<32}{text.percent(found[name] / total['real']):>10}"
              f"{text.percent(wrong[name] / total['strangers']):>10}")


if __name__ == "__main__":
    main()
