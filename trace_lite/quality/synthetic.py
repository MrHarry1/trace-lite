"""Свои размеченные данные: обычная жизнь счетов, схемы и похожие на них честные ситуации.

Все счета и операции выдуманы. Границы случайных параметров нарочно шире порогов системы:
часть схем она должна пропустить, а часть честных операций принять за подозрительные.
Так видно, где проходят её пределы.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from random import Random

import pandas as pd

from trace_lite.codes import (
    AMOUNT,
    CHAIN,
    FAN_IN,
    NIGHT_BURST,
    RING,
    SPLIT_MERGE,
    STRUCTURING,
    TWO_CITIES,
)

START = datetime(2026, 9, 1)
DAYS = 30
PEOPLE = 260
SHOPS = 16
BACKGROUND = 1500
CITIES = {"Актобе": 30, "Астана": 24, "Алматы": 20, "Караганда": 10, "Атырау": 8, "Шымкент": 8}
FAR = {"Актобе": "Алматы", "Астана": "Шымкент", "Алматы": "Актобе", "Караганда": "Атырау",
       "Атырау": "Астана", "Шымкент": "Актобе"}
STRANGER = "Посторонний перевод рядом с посредником"
BUSY = "Получил крупную сумму и за час расплатился с несколькими"


@dataclass(frozen=True)
class Labelled:
    """Операции и правильные ответы к ним."""

    transactions: pd.DataFrame
    suspicious: dict[str, str]  # операция и вид схемы, в которую она входит
    tricky: dict[str, str]  # честная операция, похожая на подозрительную, и что это на самом деле

    def cut(self, days: int) -> Iterator[Labelled]:
        """Тот же месяц, разрезанный на короткие файлы. Система не видит, что было до и после куска."""
        part = (self.transactions["timestamp"] - START) // timedelta(days=days)
        for _, table in self.transactions.groupby(part):
            ids = set(table["transaction_id"])
            yield Labelled(
                table.reset_index(drop=True),
                {item: kind for item, kind in self.suspicious.items() if item in ids},
                {item: what for item, what in self.tricky.items() if item in ids})


class _World:
    """Выдуманные люди и магазины, между которыми ходят деньги."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)
        self.people = [f"TST{number:04}" for number in range(1, PEOPLE + 1)]
        self.shops = [f"TST{number:04}" for number in range(PEOPLE + 1, PEOPLE + SHOPS + 1)]
        self.city = {a: self.random.choices(list(CITIES), list(CITIES.values()))[0] for a in self.people}
        self.typical = {a: self.random.lognormvariate(9.2, 0.5) for a in self.people}
        self.age = {a: self.random.randint(40, 2200) for a in self.people}
        self.free = self.random.sample(self.people, len(self.people))  # счета для схем берём без повторов
        self.rows: list[dict[str, object]] = []

    def take(self, count: int, *, new: float = 0.0) -> list[str]:
        """Несколько ещё не занятых счетов. Часть из них можно сделать недавно открытыми."""
        accounts = [self.free.pop() for _ in range(count)]
        for account in accounts:
            if self.random.random() < new:
                self.age[account] = self.random.randint(3, 28)
        return accounts

    def moment(self, first_hour: float, last_hour: float) -> datetime:
        """Случайный день и время в заданных часах, с запасом до конца месяца."""
        day = self.random.randint(0, DAYS - 5)
        return START + timedelta(days=day, hours=self.random.uniform(first_hour, last_hour))

    def pay(self, time: datetime, sender: str, receiver: str, amount: float, *,
            scheme: str = "", tricky: str = "", channel: str = "mobile", city: str = "") -> datetime:
        """Записывает операцию и возвращает её время."""
        step = 10 if amount < 20_000 else 100
        self.rows.append({
            "timestamp": time.replace(microsecond=0),
            "sender_account": sender,
            "receiver_account": receiver,
            "amount": max(step, round(amount / step) * step),
            "channel": channel,
            "city": city or self.city[sender],
            "sender_account_age_days": self.age[sender] + (time - START).days,
            "scheme": scheme,
            "tricky": tricky,
        })
        return time

    # --- Обычная жизнь ---

    def everyday(self) -> None:
        """Покупки и небольшие переводы, изредка ночью."""
        for _ in range(BACKGROUND):
            sender = self.random.choice(self.people)
            is_night = self.random.random() < 0.03
            time = self.moment(0, 6) if is_night else self.moment(7, 24)
            time += timedelta(days=self.random.randint(0, 4))
            amount = self.typical[sender] * self.random.lognormvariate(0, 0.55)
            if self.random.random() < 0.6:
                channel = self.random.choice(("card", "card", "web"))
                self.pay(time, sender, self.random.choice(self.shops), amount, channel=channel)
            else:
                friend = self.random.choice([a for a in self.people if a != sender])
                self.pay(time, sender, friend, amount)

    # --- Схемы ---

    def chain(self) -> None:
        accounts = self.take(self.random.randint(3, 7), new=0.7)
        time, amount = self.moment(9, 20), self.random.uniform(150_000, 900_000)
        for sender, receiver in pairwise(accounts):
            self.pay(time, sender, receiver, amount, scheme=CHAIN)
            time += timedelta(minutes=self.random.uniform(5, 70))
            amount *= self.random.uniform(0.88, 0.99)

    def split_merge(self) -> None:
        source, splitter, end, *middle = self.take(self.random.randint(6, 8), new=0.7)
        time, amount = self.moment(9, 20), self.random.uniform(300_000, 900_000)
        self.pay(time, source, splitter, amount, scheme=SPLIT_MERGE)
        shares = [self.random.uniform(0.7, 1.3) for _ in middle]
        for account, share in zip(middle, shares):
            part = amount * self.random.uniform(0.95, 0.99) * share / sum(shares)
            sent = self.pay(time + timedelta(minutes=self.random.uniform(3, 50)), splitter, account, part,
                            scheme=SPLIT_MERGE)
            self.pay(sent + timedelta(minutes=self.random.uniform(3, 65)), account, end,
                     part * self.random.uniform(0.93, 0.99), scheme=SPLIT_MERGE)

    def ring(self) -> None:
        accounts = self.take(self.random.randint(3, 6))
        time, amount = self.moment(8, 14), self.random.uniform(100_000, 500_000)
        for sender, receiver in zip(accounts, [*accounts[1:], accounts[0]]):
            self.pay(time, sender, receiver, amount, scheme=RING)
            time += timedelta(minutes=self.random.uniform(30, 360))
            amount *= self.random.uniform(0.93, 0.995)

    def fan_in(self) -> None:
        collector, end, *payers = self.take(self.random.randint(6, 14))
        self.age[collector] = self.random.randint(3, 60)
        first, hours, total = self.moment(9, 18), self.random.uniform(8, 60), 0.0
        last = first
        for payer in payers:
            amount = self.random.uniform(8_000, 50_000)
            last = max(last, self.pay(first + timedelta(hours=self.random.uniform(0, hours)), payer, collector,
                                      amount, scheme=FAN_IN))
            total += amount
        self.pay(last + timedelta(hours=self.random.uniform(0.5, 30)), collector, end,
                 total * self.random.uniform(0.75, 0.98), scheme=FAN_IN)

    def structuring(self) -> None:
        sender, receiver = self.take(2)
        limit = self.random.choice((50_000, 100_000, 200_000, 500_000))
        time = self.moment(9, 15)
        for _ in range(self.random.randint(3, 7)):
            self.pay(time, sender, receiver, limit * self.random.uniform(0.975, 0.999), scheme=STRUCTURING)
            time += timedelta(hours=self.random.uniform(0.2, 5))

    def night_burst(self) -> None:
        victim, *receivers = self.take(self.random.randint(4, 7))
        time = self.moment(0.5, 4.5)
        for receiver in receivers:
            self.pay(time, victim, receiver, self.random.uniform(15_000, 120_000), scheme=NIGHT_BURST)
            time += timedelta(minutes=self.random.uniform(1, 12))

    def amount(self) -> None:
        sender, receiver = self.take(2)
        amount = self.typical[sender] * self.random.uniform(7, 60)
        self.pay(self.moment(9, 23), sender, receiver, amount, scheme=AMOUNT)

    def two_cities(self) -> None:
        """Подозрительна только вторая операция: первую сделал владелец."""
        victim, = self.take(1)
        time, typical = self.moment(10, 21), self.typical[victim]
        channel = self.random.choice(("card", "atm"))
        self.pay(time, victim, self.random.choice(self.shops), typical, channel="card")
        self.pay(time + timedelta(minutes=self.random.uniform(10, 50)), victim, self.random.choice(self.shops),
                 typical * self.random.uniform(1.2, 6), scheme=TWO_CITIES, channel=channel,
                 city=FAR[self.city[victim]])

    # --- Честные ситуации, похожие на подозрительные ---

    def salary(self) -> None:
        employer, *workers = self.take(1) + self.random.sample(self.people, 18)
        time = self.moment(9, 17)
        for worker in workers:
            if worker != employer:
                self.pay(time, employer, worker, self.random.uniform(150_000, 420_000), tricky="Зарплата")
            time += timedelta(minutes=self.random.uniform(0.5, 4))

    def big_purchase(self) -> None:
        buyer, = self.take(1)
        self.pay(self.moment(10, 20), buyer, self.random.choice(self.shops),
                 self.random.uniform(400_000, 3_000_000), tricky="Крупная покупка в магазине", channel="card")

    def private_car(self) -> None:
        buyer, seller = self.take(2)
        self.pay(self.moment(10, 19), buyer, seller, self.random.uniform(1_500_000, 5_000_000),
                 tricky="Купил машину у частного лица")

    def gift(self) -> None:
        organiser, *friends = self.take(1) + self.random.sample(self.people, 11)
        first = last = self.moment(9, 14)
        for friend in friends:
            if friend != organiser:
                moment = first + timedelta(hours=self.random.uniform(0, 30))
                last = max(last, self.pay(moment, friend, organiser, 5_000, tricky="Складчина на подарок"))
        self.pay(last + timedelta(hours=3), organiser, self.random.choice(self.shops), 48_000,
                 tricky="Купил подарок на собранное", channel="card")

    def rent(self) -> None:
        parent, student, owner = self.take(3)
        time, amount = self.moment(10, 20), self.random.uniform(90_000, 160_000)
        self.pay(time, parent, student, amount, tricky="Родители прислали деньги на аренду")
        self.pay(time + timedelta(minutes=self.random.uniform(5, 120)), student, owner,
                 amount * self.random.uniform(0.85, 1.0), tricky="Студент сразу заплатил за аренду")

    def debts(self) -> None:
        person, *friends = self.take(1) + self.random.sample(self.people, 5)
        time = self.moment(11, 21)
        for friend in friends:
            if friend != person:
                self.pay(time, person, friend, self.random.uniform(3_000, 25_000), tricky="Раздал долги за вечер")
            time += timedelta(minutes=self.random.uniform(1, 6))

    def small_business(self) -> None:
        """Мастер принимает оплату переводами и каждый вечер отправляет выручку на другой счёт."""
        master, savings = self.take(2)
        for day in range(2, 24):
            total, evening = 0.0, START + timedelta(days=day, hours=20)
            for client in self.random.sample(self.people, self.random.randint(2, 5)):
                if client not in (master, savings):
                    amount = self.random.uniform(3_000, 15_000)
                    self.pay(evening - timedelta(hours=self.random.uniform(1, 10)), client, master, amount,
                             tricky="Оплата услуг мастеру")
                    total += amount
            self.pay(evening, master, savings, total * 0.9, tricky="Мастер переводит выручку")

    def vpn(self) -> None:
        person, = self.take(1)
        time = self.moment(10, 22)
        self.pay(time, person, self.random.choice(self.shops), self.typical[person], channel="card")
        self.pay(time + timedelta(minutes=20), person, self.random.choice(self.shops),
                 self.typical[person] * self.random.uniform(0.6, 2.5), channel="web",
                 city=FAR[self.city[person]], tricky="Покупка через VPN")

    # --- Посторонние переводы в тот же час ---

    def fan_out(self) -> None:
        """Посредник раздал сумму частями на разные счета, и вместе они больше не сходятся."""
        source, splitter, *ends = self.take(self.random.randint(4, 6), new=0.7)
        time, amount = self.moment(9, 20), self.random.uniform(150_000, 900_000)
        self.pay(time, source, splitter, amount, scheme=CHAIN)
        shares = [self.random.uniform(0.7, 1.3) for _ in ends]
        for account, share in zip(ends, shares):
            self.pay(time + timedelta(minutes=self.random.uniform(3, 50)), splitter, account,
                     amount * self.random.uniform(0.9, 0.99) * share / sum(shares), scheme=CHAIN)

    def gathered(self) -> None:
        """Посредник собрал за полчаса несколько поступлений и отправил их дальше одной суммой."""
        mule, end, *victims = self.take(self.random.randint(4, 6), new=0.7)
        time, total = self.moment(9, 20), 0.0
        for victim in victims:
            amount = self.random.uniform(40_000, 250_000)
            self.pay(time + timedelta(minutes=self.random.uniform(0, 30)), victim, mule, amount, scheme=CHAIN)
            total += amount
        self.pay(time + timedelta(minutes=self.random.uniform(32, 58)), mule, end,
                 total * self.random.uniform(0.9, 0.99), scheme=CHAIN)

    def strangers(self) -> None:
        """У каждого посредника рядом один-три перевода, которые к схеме не относятся.

        Чаще это обычные суммы, но каждая четвёртая сравнима с той, что идёт по цепочке.
        """
        moving = [row for row in self.rows if row["scheme"] in (CHAIN, SPLIT_MERGE)]
        senders = {row["sender_account"] for row in moving}
        outsiders = [a for a in self.people if a not in senders | {row["receiver_account"] for row in moving}]
        for row in moving:
            if row["receiver_account"] not in senders:
                continue  # здесь цепочка закончилась, дальше деньги не уходят
            for _ in range(self.random.randint(1, 3)):
                pair = [row["receiver_account"], self.random.choice(outsiders)]
                sender, receiver = self.random.sample(pair, 2)
                is_big = self.random.random() < 0.25
                amount = (row["amount"] * self.random.uniform(0.05, 0.6) if is_big
                          else self.typical[sender] * self.random.lognormvariate(0, 0.55))
                self.pay(row["timestamp"] + timedelta(minutes=self.random.uniform(0, 60)), sender, receiver, amount,
                         tricky=STRANGER)

    def busy_hour(self) -> None:
        """Человек получил крупную сумму и за час расплатился с несколькими знакомыми."""
        person, payer, *friends = self.take(2) + self.random.sample(self.people, self.random.randint(3, 7))
        time, amount = self.moment(9, 20), self.random.uniform(150_000, 600_000)
        self.pay(time, payer, person, amount, tricky=BUSY)
        for friend in friends:
            if friend not in (person, payer):
                self.pay(time + timedelta(minutes=self.random.uniform(3, 58)), person, friend,
                         amount * self.random.uniform(0.03, 0.4), tricky=BUSY)


def generate(seed: int = 1, *, crowded: bool = False) -> Labelled:
    """Месяц операций с разметкой. Одинаковый seed всегда даёт одинаковые данные.

    crowded добавляет к тем же операциям посторонние переводы рядом с посредниками.
    """
    world = _World(seed)
    scenes = (
        (world.chain, 5), (world.split_merge, 2), (world.ring, 3), (world.fan_in, 3), (world.structuring, 3),
        (world.night_burst, 3), (world.amount, 6), (world.two_cities, 5),
        (world.salary, 2), (world.big_purchase, 4), (world.private_car, 1), (world.gift, 2), (world.rent, 2),
        (world.debts, 2), (world.small_business, 1), (world.vpn, 3),
    )
    for scene, times in scenes:
        for _ in range(times):
            scene()
    world.everyday()
    if crowded:
        world.random = Random(f"crowded {seed}")  # своя случайность: остальные операции месяца не меняются
        for scene in (world.fan_out, world.gathered, world.busy_hour):
            for _ in range(3):
                scene()
        world.strangers()

    table = pd.DataFrame(world.rows).sort_values("timestamp", ignore_index=True, kind="stable")
    table.insert(0, "transaction_id", [f"S{number:05}" for number in range(1, len(table) + 1)])
    table["sender_account_age_days"] = table["sender_account_age_days"].astype(float)
    table["amount"] = table["amount"].astype(float)
    ids = table["transaction_id"]
    return Labelled(
        transactions=table.drop(columns=["scheme", "tricky"]),
        suspicious={i: kind for i, kind in zip(ids, table["scheme"]) if kind},
        tricky={i: note for i, note in zip(ids, table["tricky"]) if note},
    )
