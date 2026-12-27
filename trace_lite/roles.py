"""Роли счетов в схемах. Роль объясняет, что счёт делал, и не означает вину владельца."""

from __future__ import annotations

MULE = "Посредник"
SPLITTER = "Дробит сумму"
COLLECTOR = "Собирает деньги"
RING_MEMBER = "Участник круга"
FINAL = "Конечный получатель"
SERIES_SENDER = "Отправитель серии"
SERIES_RECEIVER = "Получатель серии"
TRAVELER = "Платил в двух городах"
UNUSUAL_SENDER = "Отправил необычную сумму"

SOURCE = "Источник денег"
PAYER = "Перевёл в сбор"
HOLDER = "Держит сбор"
NIGHT_RECEIVER = "Получил ночной перевод"
UNUSUAL_RECEIVER = "Получил необычную сумму"

MERCHANT = "Магазин или сервис"
EMPLOYER = "Похоже на работодателя"
ORDINARY = "Обычный счёт"

# Владелец мог пострадать сам или просто получил деньги. Одних таких ролей мало
# для высокого риска: сначала надо проверять тех, кто двигал деньги дальше.
PASSIVE = frozenset({SOURCE, PAYER, HOLDER, NIGHT_RECEIVER, UNUSUAL_RECEIVER})
POSSIBLE_VICTIMS = frozenset({SOURCE, PAYER})
