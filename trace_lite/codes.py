"""Коды признаков и их названия на экране."""

from __future__ import annotations

# Схемы из нескольких операций.
CHAIN = "chain"
SPLIT_MERGE = "split_merge"
RING = "ring"
FAN_IN = "fan_in"
COLLECTION = "collection"
STRUCTURING = "structuring"
NIGHT_BURST = "night_burst"
DAY_BURST = "day_burst"
TWO_CITIES = "two_cities"

# Признаки одной операции.
AMOUNT = "amount"
NIGHT = "night"
NEW_ACCOUNT = "new_account"
NEW_RECIPIENT = "new_recipient"
NEAR_LIMIT = "near_limit"
OWN_TRANSFER = "own_transfer"

NAMES = {
    CHAIN: "Цепочка посредников",
    SPLIT_MERGE: "Раздробили и собрали",
    RING: "Деньги по кругу",
    FAN_IN: "Сбор и быстрый вывод",
    COLLECTION: "Сбор без быстрого вывода",
    STRUCTURING: "Серия ниже порога",
    NIGHT_BURST: "Ночная серия",
    DAY_BURST: "Серия переводов днём",
    TWO_CITIES: "Два города",
    AMOUNT: "Необычная сумма",
    NIGHT: "Ночное время",
    NEW_ACCOUNT: "Новый счёт",
    NEW_RECIPIENT: "Новый получатель",
    NEAR_LIMIT: "Чуть ниже порога",
    OWN_TRANSFER: "Операция счёта",
}

# Как заплатили. Незнакомый канал показываем так, как он записан в файле.
CHANNELS = {"mobile": "мобильное приложение", "web": "через сайт", "card": "картой", "atm": "через банкомат"}

# Признаки, которые придумала команда: в примерах из условия кейса их нет.
OWN_IDEAS = (RING, SPLIT_MERGE, TWO_CITIES)
