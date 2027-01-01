"""Портрет счёта: чем он живёт обычно. На этом фоне видно необычное."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from trace_lite.config import Thresholds
from trace_lite.ledger import Ledger, Transfer


@dataclass(frozen=True, slots=True)
class Profile:
    """Обычное поведение счёта по данным файла."""

    account: str
    payers: int  # сколько разных счетов ему платили
    active_days: int  # в скольких разных днях он получал деньги
    home_city: str | None  # город, где счёт платит чаще всего
    opened: date | None  # дата открытия известна, если счёт хоть раз платил
    is_merchant: bool  # только получает, и от многих: магазин или сервис
    payroll: frozenset[str]  # операции дневных рассылок многим сразу: похоже на зарплату

    @property
    def is_payroll(self) -> bool:
        """Есть ли у счёта хоть одна такая рассылка."""
        return bool(self.payroll)

    def age_on(self, moment: date) -> int | None:
        """Возраст счёта в днях на дату операции."""
        return None if self.opened is None else (moment - self.opened).days


def build_profiles(ledger: Ledger, limits: Thresholds) -> dict[str, Profile]:
    """Собирает портреты всех счетов файла."""
    return {account: _profile(account, ledger, limits) for account in ledger.accounts}


def _profile(account: str, ledger: Ledger, limits: Thresholds) -> Profile:
    sent = ledger.outgoing.get(account, [])
    received = ledger.incoming.get(account, [])
    payers = len({item.sender for item in received})
    active_days = len({item.time.date() for item in received})
    cities = Counter(item.city for item in sent)
    opened = next(
        (item.time.date() - timedelta(days=int(item.sender_age)) for item in sent
         if item.sender_age is not None),
        None,
    )
    return Profile(
        account=account,
        payers=payers,
        active_days=active_days,
        home_city=cities.most_common(1)[0][0] if cities else None,
        opened=opened,
        is_merchant=not sent and payers >= limits.merchant_payers
        and active_days >= limits.merchant_days
        and median(item.amount for item in received) < ledger.large_from(limits),
        payroll=_payroll(account, ledger, limits),
    )


def _payroll(account: str, ledger: Ledger, limits: Thresholds) -> frozenset[str]:
    """Операции дневных рассылок многим получателям за короткое время. Остальные переводы счёта проверяем как обычно.

    Работодатель платит из своих денег. Если больше половины суммы пришло на счёт только что,
    это не зарплата: так посредник раздаёт чужие деньги.
    """
    window, just_now = timedelta(hours=limits.payroll_hours), timedelta(minutes=limits.transit_minutes)
    day_start, day_end = limits.payroll_day
    daytime = [item for item in ledger.outgoing.get(account, []) if day_start <= item.time.hour < day_end]
    found: set[str] = set()
    for index, first in enumerate(daytime):
        batch: list[Transfer] = [item for item in daytime[index:] if item.time - first.time <= window]
        if len({item.receiver for item in batch}) < limits.payroll_receivers:
            continue
        arrived = ledger.received_before(batch[-1], batch[-1].time - first.time + just_now)
        if sum(item.amount for item in arrived) <= sum(item.amount for item in batch) / 2:
            found.update(item.id for item in batch)
    return frozenset(found)
