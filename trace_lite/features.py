"""Признаки одной операции: чем она отличается от обычной жизни счёта."""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from trace_lite import text
from trace_lite.codes import (
    AMOUNT,
    NEAR_LIMIT,
    NEW_ACCOUNT,
    NEW_RECIPIENT,
    NIGHT,
    NIGHT_BURST,
    STRUCTURING,
    TWO_CITIES,
)
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme
from trace_lite.schemes.bursts import is_night
from trace_lite.schemes.structuring import limit_above
from trace_lite.scoring import Signal


@dataclass(frozen=True, slots=True)
class Usual:
    """Обычная сумма, с которой сравниваем операцию."""

    amount: float
    is_own: bool  # True: медиана самого счёта, False: медиана файла


class Features:
    """Собирает признаки операций на фоне портретов счетов и найденных схем."""

    def __init__(
        self, ledger: Ledger, profiles: dict[str, Profile], schemes: Sequence[Scheme], config: Config
    ) -> None:
        self._ledger = ledger
        self._profiles = profiles
        self._config = config
        self._from_schemes: dict[str, list[Signal]] = defaultdict(list)
        for scheme in schemes:
            for item, signal in scheme.transfer_signals.items():
                self._from_schemes[item].append(signal)
        self._usual = _usual_amounts(ledger, schemes, config)
        self._first_contacts = _first_contacts(ledger, config)

    def signals(self, item: Transfer) -> list[Signal]:
        """Все признаки операции: сначала схемы, потом остальные, внутри по весу."""
        from_schemes = self._from_schemes[item.id]
        codes = {signal.code for signal in from_schemes}
        own = [signal for signal in self._own_signals(item, codes) if signal]
        return [*_heaviest_first(from_schemes), *_heaviest_first(own)]

    def usual(self, item: Transfer) -> Usual:
        """Обычная сумма отправителя без этой операции."""
        return self._usual[item.id]

    def versus_usual(self, item: Transfer) -> str:
        """Сравнение словами: «в 8 раз выше обычной для счёта»."""
        usual = self.usual(item)
        whose = "обычной для счёта" if usual.is_own else "обычной по файлу (у счёта мало своих операций)"
        return f"{text.times(item.amount / usual.amount)} выше {whose}"

    def calm_reason(self, item: Transfer) -> str:
        """Причина низкой оценки: почему операция выглядит обычной."""
        if item.id in self._profiles[item.sender].payroll:
            return "Похоже на зарплатную рассылку: много получателей за короткое время днём"
        usual = self.usual(item)
        whose = "счёта" if usual.is_own else "файла"
        return f"Обычная операция: {text.money(item.amount)} при медиане {whose} {text.money(usual.amount)}"

    def _own_signals(self, item: Transfer, codes: set[str]) -> list[Signal | None]:
        night = self._night(item) if NIGHT_BURST not in codes else None
        if item.id in self._profiles[item.sender].payroll:
            return [night]
        return [
            night,
            self._amount(item, is_stolen_card=TWO_CITIES in codes),
            self._new_account(item),
            self._new_recipient(item),
            self._near_limit(item) if STRUCTURING not in codes else None,
        ]

    def _night(self, item: Transfer) -> Signal | None:
        if not is_night(item, self._config):
            return None
        return Signal(NIGHT, self._config.weights.night, f"Операция ночью, в {text.clock(item.time)}")

    def _amount(self, item: Transfer, is_stolen_card: bool) -> Signal | None:
        """Сумма намного выше обычной. Для покупок в магазине вес ниже."""
        weights, usual = self._config.weights, self.usual(item)
        ratio = item.amount / usual.amount
        step = sum(ratio >= border for border in self._config.thresholds.amount_steps) - 1
        if step < 0:
            return None
        fact = f"Сумма {self.versus_usual(item)}: {text.money(item.amount)} против {text.money(usual.amount)}"
        shop = self._profiles[item.receiver]
        # Крупная покупка в магазине обычна, но украденной картой платят именно там.
        if not shop.is_merchant or is_stolen_card:
            return Signal(AMOUNT, weights.amount[step], fact)
        payers = text.plural(shop.payers, "плательщик", "плательщика", "плательщиков")
        return Signal(AMOUNT, weights.amount_to_merchant[step],
                      f"{fact}. Получатель похож на магазин ({payers}), поэтому вес снижен")

    def _new_account(self, item: Transfer) -> Signal | None:
        """Крупная сумма прошла через недавно открытый счёт."""
        if not self._ledger.is_large(item, self._config):
            return None
        for account, whose in ((item.sender, "отправителя"), (item.receiver, "получателя")):
            age = self._profiles[account].age_on(item.time.date())
            if age is not None and 0 <= age <= self._config.thresholds.new_account_days:
                days = text.plural(age, "день", "дня", "дней")
                return Signal(NEW_ACCOUNT, self._config.weights.new_account, is_supporting=True,
                              text=f"Новый счёт {whose} ({days}) и крупная сумма {text.money(item.amount)}")
        return None

    def _new_recipient(self, item: Transfer) -> Signal | None:
        """Первый перевод человеку, и сразу сумма намного больше обычной."""
        is_big = item.amount >= self.usual(item).amount * self._config.thresholds.amount_steps[1]
        if not is_big or item.id not in self._first_contacts or self._profiles[item.receiver].is_merchant:
            return None
        return Signal(NEW_RECIPIENT, self._config.weights.new_recipient,
                      "Новый получатель: первый перевод ему, и сразу большая сумма")

    def _near_limit(self, item: Transfer) -> Signal | None:
        """Одна сумма чуть ниже круглого порога. Серию таких сумм ищет structuring."""
        limit = limit_above(item.amount, self._config)
        if not limit or self._profiles[item.receiver].is_merchant:
            return None
        return Signal(NEAR_LIMIT, self._config.weights.near_limit,
                      f"Сумма чуть ниже круглого порога: {text.money(item.amount)} вместо {text.money(limit)}")


def _heaviest_first(signals: Sequence[Signal]) -> list[Signal]:
    return sorted(signals, key=lambda signal: -signal.weight)


def _usual_amounts(ledger: Ledger, schemes: Sequence[Scheme], config: Config) -> dict[str, Usual]:
    """Медиана остальных операций отправителя. Если их мало, берём медиану файла.

    Операции из той же схемы не учитываются, иначе серия сама себе задаёт норму.
    """
    together: dict[str, set[str]] = defaultdict(set)
    for scheme in schemes:
        ids = scheme.transfer_ids
        for item in ids:
            together[item] |= ids
    result = {}
    for sender, outgoing in ledger.outgoing.items():
        ordered = sorted(item.amount for item in outgoing)
        for item in outgoing:
            rest = ordered.copy()
            for other in {item.id} | together[item.id]:
                if ledger.by_id[other].sender == sender:
                    del rest[bisect_left(rest, ledger.by_id[other].amount)]
            is_own = len(rest) >= config.thresholds.own_history_min
            result[item.id] = Usual(median(rest) if is_own else ledger.median_amount, is_own)
    return result


def _first_contacts(ledger: Ledger, config: Config) -> set[str]:
    """Операции, в которых счёт с историей впервые платит этому получателю."""
    first = set()
    for outgoing in ledger.outgoing.values():
        known: set[str] = set()
        for index, item in enumerate(outgoing):
            if item.receiver not in known and index >= config.thresholds.own_history_min:
                first.add(item.id)
            known.add(item.receiver)
    return first
