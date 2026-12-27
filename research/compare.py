"""Зачем нужны схемы: сравнение с простыми правилами и с Isolation Forest.

Простые правила взяты из примеров в условии кейса: каждое срабатывание сразу считается тревогой.
Isolation Forest обучен без разметки на признаках каждой операции и помечает столько же
операций, сколько TRACE Lite.

    pip install -r requirements-dev.txt
    python -m research.compare
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd
from sklearn.ensemble import IsolationForest

from trace_lite import analyze, load_transactions, text
from trace_lite.config import DEFAULT, LEVEL_HIGH
from trace_lite.ledger import Ledger
from trace_lite.profiles import build_profiles
from trace_lite.quality import Labelled, measure
from trace_lite.schemes.bursts import is_night
from trace_lite.schemes.structuring import limit_above

DEMO = Path(__file__).resolve().parent.parent / "data" / "transactions.csv"


def simple_rules(month: Labelled) -> set[str]:
    """Шесть правил из условия кейса. Магазины из правила про многих отправителей исключены."""
    ledger = Ledger(month.transactions)
    limits = DEFAULT.thresholds
    profiles = build_profiles(ledger, limits)
    usual = month.transactions.groupby("sender_account")["amount"].median()
    alarms = set()
    for item in ledger.transfers:
        is_large = ledger.is_large(item, DEFAULT)
        arrived = ledger.received_before(item.sender, item.time, timedelta(hours=1))
        senders = {
            other.sender for other in ledger.incoming[item.receiver]
            if abs(other.time - item.time) <= timedelta(hours=limits.fan_in_hours)
            and not profiles[item.receiver].is_merchant
        }
        if (
            item.amount >= 10 * usual[item.sender]
            or is_night(item, DEFAULT)
            or (is_large and (item.sender_age or 0) <= limits.new_account_days)
            or (is_large and any(
                other.amount * limits.transit_keep <= item.amount <= other.amount for other in arrived))
            or len(senders) >= limits.fan_in_senders
            or limit_above(item.amount, DEFAULT)
        ):
            alarms.add(item.id)
    return alarms


def isolation_forest(month: Labelled) -> set[str]:
    """Самые необычные операции по мнению модели без учителя."""
    table = month.transactions
    analysis = analyze(table)
    features = pd.DataFrame({
        "ratio": [item.amount / analysis.features.usual(item).amount for item in analysis.ledger.transfers],
        "amount": [item.amount for item in analysis.ledger.transfers],
        "hour": [item.time.hour + item.time.minute / 60 for item in analysis.ledger.transfers],
        "age": [item.sender_age or 0 for item in analysis.ledger.transfers],
        "sent_hour": [_nearby(analysis.ledger.outgoing[item.sender], item) for item in analysis.ledger.transfers],
        "received_hour": [_nearby(analysis.ledger.incoming[item.sender], item) for item in analysis.ledger.transfers],
    })
    count = sum(found.score >= LEVEL_HIGH for found in analysis.transfers.values())
    scores = IsolationForest(n_estimators=300, random_state=7).fit(features).score_samples(features)
    order = pd.Series(scores, index=[item.id for item in analysis.ledger.transfers]).sort_values()
    return set(order.index[:count])


def _nearby(items: list, item) -> int:
    """Сколько операций счёта рядом по времени, в пределах часа."""
    return sum(abs(other.time - item.time) <= timedelta(hours=1) for other in items)


def main() -> None:
    """Печатает таблицу сравнения."""
    demo = Labelled(load_transactions(DEMO).transactions, {}, {})
    methods = {"Простые правила": simple_rules, "Isolation Forest": isolation_forest, "TRACE Lite": None}
    print(f"{'':<18}{'точность':>10}{'полнота':>10}{'тревог в демо-файле':>22}")
    for name, detector in methods.items():
        if detector:
            quality, alarms = measure(detector=detector), len(detector(demo))
        else:
            quality = measure()
            alarms = sum(found.score >= LEVEL_HIGH for found in analyze(demo.transactions).transfers.values())
        print(f"{name:<18}{text.percent(quality.precision):>10}{text.percent(quality.recall):>10}{alarms:>22}")


if __name__ == "__main__":
    main()
