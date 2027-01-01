"""Единый конвейер: из таблицы операций получает оценки, схемы и роли счетов.

``analyze`` вызывают и интерфейс, и команда, которая пишет results.csv. Случайности внутри
нет: одинаковый файл всегда даёт одинаковые оценки.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

import pandas as pd

from trace_lite import roles, text
from trace_lite.accounts import AccountRisk
from trace_lite.codes import AMOUNT
from trace_lite.config import DEFAULT, HIGH, LEVEL_MEDIUM, Config
from trace_lite.features import Features
from trace_lite.ledger import Ledger, Transfer
from trace_lite.opinion import Opinion, second_opinion
from trace_lite.profiles import Profile, build_profiles
from trace_lite.schemes import find_schemes
from trace_lite.schemes.base import Scheme, role_signal
from trace_lite.scoring import Assessment, assess


@dataclass(frozen=True)
class Analysis:
    """Всё, что система узнала о файле."""

    ledger: Ledger
    profiles: dict[str, Profile]
    features: Features
    schemes: list[Scheme]  # в порядке проверки, от самых важных
    transfers: dict[str, Assessment]
    accounts: dict[str, Assessment]
    roles: dict[str, str]
    transactions: pd.DataFrame  # исходная таблица и колонки risk_score, risk_level, reasons
    account_table: pd.DataFrame

    def schemes_of(self, account: str) -> list[Scheme]:
        """Схемы, в которых участвует счёт."""
        return [scheme for scheme in self.schemes if account in scheme.roles]

    def schemes_with(self, transfer_id: str) -> list[Scheme]:
        """Схемы, в которые входит операция. Их бывает несколько."""
        return [scheme for scheme in self.schemes if transfer_id in scheme.transfer_ids]

    def riskiest(self, scheme: Scheme) -> Assessment:
        """Самая высокая оценка среди операций схемы. Она же оценка всего дела."""
        return _riskiest(scheme, self.transfers)

    @cached_property
    def opinion(self) -> Opinion:
        """Второе мнение обученной модели. Считается, когда понадобится, и на оценки не влияет."""
        return second_opinion(self.ledger, (item for item, found in self.transfers.items() if found.level == HIGH))


def analyze(transactions: pd.DataFrame, config: Config = DEFAULT) -> Analysis:
    """Оценивает все операции и счета файла."""
    ledger = Ledger(transactions)
    profiles = build_profiles(ledger, config.thresholds)
    schemes = find_schemes(ledger, profiles, config)
    features = Features(ledger, profiles, schemes, config)
    transfers = {
        item.id: assess(features.signals(item), features.calm_reason(item)) for item in ledger.transfers
    }
    singles = _single_amounts(ledger, profiles, features, schemes, transfers, config)
    schemes = _in_order_of_review([*schemes, *singles], transfers)

    risk = AccountRisk(ledger, profiles, schemes, transfers, config)
    assessed = {account: risk.assess(account) for account in ledger.accounts}
    accounts = {account: assessment for account, (assessment, _) in assessed.items()}
    account_roles = {account: role for account, (_, role) in assessed.items()}
    return Analysis(
        ledger, profiles, features, schemes, transfers, accounts, account_roles,
        _transaction_table(transactions, transfers),
        _account_table(ledger, accounts, account_roles),
    )


def _single_amounts(
    ledger: Ledger, profiles: Mapping[str, Profile], features: Features, schemes: Sequence[Scheme],
    transfers: dict[str, Assessment], config: Config,
) -> list[Scheme]:
    """Одиночные необычные суммы тоже становятся делами, если оценка средняя или высокая."""
    covered = {item for scheme in schemes for item in scheme.transfer_ids}
    return [
        _single_amount(item, profiles[item.receiver], transfers[item.id], features, config) for item in ledger.transfers
        if item.id not in covered and transfers[item.id].score >= LEVEL_MEDIUM
    ]


def _single_amount(
    item: Transfer, receiver: Profile, found: Assessment, features: Features, config: Config
) -> Scheme:
    amount, versus = text.money(item.amount), features.versus_usual(item)
    payers = text.plural(receiver.payers, "счёт", "счёта", "счетов")
    hint = (f"Получатель похож на магазин: ему платили {payers}."
            if receiver.is_merchant else "Схемы вокруг не видно, стоит уточнить цель перевода.")
    return Scheme(
        kind=AMOUNT,
        transfers=(item,),
        sources=(item,),
        story=f"{item.sender} → {item.receiver}: {amount}, {versus}. {hint}",
        roles={item.sender: roles.UNUSUAL_SENDER, item.receiver: roles.UNUSUAL_RECEIVER},
        transfer_signals={},
        account_signals={  # средняя оценка операции счёт ни в чём не подозревает
            item.sender: role_signal(
                AMOUNT, roles.UNUSUAL_SENDER,
                f"Отправил {amount}: {versus}. Возможна крупная покупка или обман", config),
            item.receiver: role_signal(
                AMOUNT, roles.UNUSUAL_RECEIVER,
                f"Получил {amount} от {item.sender}, для отправителя это необычно много", config),
        } if found.level == HIGH else {},
    )


def _in_order_of_review(schemes: list[Scheme], transfers: dict[str, Assessment]) -> list[Scheme]:
    """Сначала высокий риск, при равенстве большая сумма."""
    def key(scheme: Scheme) -> tuple[int, float, str]:
        return -_riskiest(scheme, transfers).score, -scheme.amount, scheme.id
    return sorted(schemes, key=key)


def _riskiest(scheme: Scheme, transfers: dict[str, Assessment]) -> Assessment:
    return max((transfers[item.id] for item in scheme.transfers), key=lambda found: found.score)


def _transaction_table(transactions: pd.DataFrame, transfers: dict[str, Assessment]) -> pd.DataFrame:
    assessed = [transfers[item] for item in transactions["transaction_id"]]
    return transactions.assign(
        risk_score=[item.score for item in assessed],
        risk_level=[item.level for item in assessed],
        reasons=["; ".join(item.reasons) for item in assessed],
    )


def _account_table(
    ledger: Ledger, accounts: dict[str, Assessment], account_roles: dict[str, str]
) -> pd.DataFrame:
    rows = []
    for account, assessment in accounts.items():
        sent, received = ledger.outgoing.get(account, []), ledger.incoming.get(account, [])
        rows.append({
            "account": account,
            "risk_score": assessment.score,
            "risk_level": assessment.level,
            "role": account_roles[account],
            "reasons": "; ".join(assessment.reasons),
            "received": sum(item.amount for item in received),
            "sent": sum(item.amount for item in sent),
            "transfers": len(sent) + len(received),
        })
    order = ["risk_score", "sent", "account"]
    return pd.DataFrame(rows).sort_values(order, ascending=[False, False, True], ignore_index=True)
