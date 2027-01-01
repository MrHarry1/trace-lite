"""Человеческие формулировки: суммы, время, склонения."""

from __future__ import annotations

from datetime import datetime, timedelta

NBSP = "\u00a0"

MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def plural(count: int, one: str, few: str, many: str) -> str:
    """Число со словом в нужной форме: 1 перевод, 2 перевода, 5 переводов."""
    tail, last = abs(count) % 100, abs(count) % 10
    if 10 < tail < 20 or last == 0 or last > 4:
        word = many
    elif last == 1:
        word = one
    else:
        word = few
    return f"{number(count)}{NBSP}{word}"


def number(value: float) -> str:
    """Целое число с пробелами между разрядами: 752 000."""
    return f"{value:,.0f}".replace(",", NBSP)


def money(value: float) -> str:
    """Сумма в тенге: 752 000 ₸."""
    return f"{number(value)}{NBSP}₸"


def amount(value: float) -> str:
    """Сумма в колонке таблицы: 752 000, а если есть тиыны, то 752 000,50."""
    whole, rest = f"{value:,.2f}".replace(",", NBSP).split(".")
    return whole if rest == "00" else f"{whole},{rest}"


def money_short(value: float) -> str:
    """Короткая сумма для крупных показателей и подписей: 52,6 млн ₸."""
    for limit, unit in ((1e9, "млрд"), (1e6, "млн")):
        if value >= limit:
            return f"{value / limit:.1f}".replace(".", ",") + f"{NBSP}{unit}{NBSP}₸"
    return money(value)


def short_name(name: str, longest: int = 12) -> str:
    """Номер счёта для рисунка. У длинного остаются начало и конец: KZ750…12345."""
    return name if len(name) <= longest else f"{name[:5]}…{name[-5:]}"


def times(ratio: float) -> str:
    """Во сколько раз: в 2,4 раза, в 35 раз. От десяти показываем целое число."""
    rounded = round(ratio, 1)
    if rounded < 10 and rounded != int(rounded):
        return f"в{NBSP}{rounded}{NBSP}раза".replace(".", ",")
    whole = round(ratio)
    is_few = whole % 10 in (2, 3, 4) and whole % 100 not in (12, 13, 14)
    return f"в{NBSP}{number(whole)}{NBSP}{'раза' if is_few else 'раз'}"


def percent(share: float) -> str:
    """Доля в процентах: целые, а мелкие доли с одним знаком. Ровно 100% пишем, только если это всё."""
    value = share * 100
    if 99.5 <= value < 100:
        shown = f"{min(value, 99.9):.1f}"
    elif value >= 10 or abs(value - round(value)) < 0.05:
        shown = f"{value:.0f}"
    else:
        shown = f"{value:.1f}"
    return shown.replace(".", ",") + "%"


def duration(delta: timedelta) -> str:
    """Длительность словами: 25 мин, 1 ч 18 мин, 2 дн 3 ч."""
    minutes = round(delta.total_seconds() / 60)
    if minutes < 1:
        return f"меньше{NBSP}минуты"
    if minutes < 48 * 60:
        return work_time(delta)
    days, hours = divmod(minutes // 60, 24)
    return f"{days}{NBSP}дн" + (f"{NBSP}{hours}{NBSP}ч" if hours else "")


def work_time(delta: timedelta) -> str:
    """Рабочее время: 14 ч 49 мин, 100 ч. На сутки не делим, потому что рабочий день короче."""
    hours, minutes = divmod(round(delta.total_seconds() / 60), 60)
    parts = [f"{number(hours)}{NBSP}ч"] if hours else []
    if minutes or not hours:
        parts.append(f"{minutes}{NBSP}мин")
    return NBSP.join(parts)


def after(delta: timedelta) -> str:
    """Через сколько: «через 25 мин», «меньше чем через минуту»."""
    if delta.total_seconds() < 60:
        return f"меньше чем через{NBSP}минуту"
    return f"через{NBSP}{duration(delta)}"


def clock(moment: datetime) -> str:
    """Время: 03:12."""
    return f"{moment:%H:%M}"


def day(moment: datetime) -> str:
    """Дата: 15 ноября."""
    return f"{moment.day}{NBSP}{MONTHS[moment.month - 1]}"


def moment(value: datetime) -> str:
    """Дата и время: 15 ноября, 14:12."""
    return f"{day(value)}, {clock(value)}"


def period(first: datetime, last: datetime) -> str:
    """От и до: «1 ноября – 30 ноября». Год нужен, только если он сменился."""
    years = ("", "") if first.year == last.year else (f"{NBSP}{first.year}", f"{NBSP}{last.year}")
    return f"{day(first)}{years[0]} – {day(last)}{years[1]}"
