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
from trace_lite.config import LEVEL_HIGH
from trace_lite.quality import Labelled, measure, simple_rules

DEMO = Path(__file__).resolve().parent.parent / "data" / "transactions.csv"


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
    methods = {
        "Простые правила": lambda month: simple_rules(month.transactions),
        "Isolation Forest": isolation_forest,
        "TRACE Lite": None,
    }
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
