"""Портрет счёта: чем он живёт обычно. На этом фоне видно необычное."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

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
    is_payroll: bool  # днём рассылает деньги многим сразу: похоже на зарплату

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
        and active_days >= limits.merchant_days,
        is_payroll=_has_payroll(sent, limits),
    )


def _has_payroll(sent: list[Transfer], limits: Thresholds) -> bool:
    """Есть ли дневная рассылка многим получателям за короткое время."""
    window = timedelta(hours=limits.payroll_hours)
    day_start, day_end = limits.payroll_day
    daytime = [item for item in sent if day_start <= item.time.hour < day_end]
    for index, first in enumerate(daytime):
        receivers = {item.receiver for item in daytime[index:] if item.time - first.time <= window}
        if len(receivers) >= limits.payroll_receivers:
            return True
    return False
