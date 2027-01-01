"""Пороги и веса признаков. Все настраиваемые числа проекта собраны здесь.

Как выбраны пороги. Мы измерили обычный фон демо-файла и поставили каждую границу
заметно выше него. В комментариях указано, что показал фон и какой взят запас.

Как складывается скор. Вес признака от 0 до 1 показывает, какую долю пути до 100
он проходит. Следующий признак проходит свою долю от оставшегося пути:

    скор = 100 * (1 - (1 - w1) * (1 - w2) * ...)

Поэтому скор не выходит за 100, несколько мелких признаков не создают ложную тревогу,
а один сильный (вес от 0.70) сразу поднимает операцию в список на проверку.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from trace_lite import roles

LEVEL_MEDIUM = 40
LEVEL_HIGH = 70

LOW, MEDIUM, HIGH = "Низкий", "Средний", "Высокий"


def level_of(score: int) -> str:
    """Уровень риска по условию кейса: 0–39 низкий, 40–69 средний, 70–100 высокий."""
    if score >= LEVEL_HIGH:
        return HIGH
    if score >= LEVEL_MEDIUM:
        return MEDIUM
    return LOW


@dataclass(frozen=True)
class Thresholds:
    """Границы, после которых поведение перестаёт быть обычным."""

    # Крупная сумма: в 5 раз больше медианы файла. В демо-файле это 50 000 ₸. Вторая граница нужна
    # короткому файлу из одних крупных переводов: там медиана сама велика.
    large_vs_median: float = 5.0
    large_always: float = 100_000.0

    # Во сколько раз сумма выше обычной для счёта. Граница «в 10 раз» равна 3,5 робастным
    # сигмам: разброс логарифма суммы внутри счёта (по MAD) равен 0,65, exp(3,5 * 0,65) ≈ 10.
    amount_steps: tuple[float, ...] = (2.0, 3.0, 5.0, 10.0, 30.0)
    own_history_min: int = 3  # меньше трёх других операций: сравниваем с медианой файла

    # Цепочка: за час ушло не меньше 80% поступившей крупной суммы. В демо-файле посредники
    # ждут не дольше 37 минут и оставляют себе до 6%.
    transit_minutes: int = 60
    transit_keep: float = 0.80
    transit_part: float = 0.05  # переводы мельче 5% суммы её частями не считаем

    # Посторонние переводы у посредника в тот же час: не больше 20% суммы. Если их больше,
    # части подобраны наугад, и без второго следа цепочка остаётся предположением.
    transit_strangers: float = 0.20

    # Кольцо: деньги вернулись отправителю через 2–5 других счетов. Паузы здесь длиннее
    # (до 3 ч 47 мин в демо-файле), поэтому окно шире, а потери на шаге допускаем меньше.
    ring_hours: int = 24
    ring_keep: float = 0.85
    ring_max_steps: int = 6

    # Сбор: разные отправители за 48 часов, и ни один не дал больше половины: иначе это один перевод
    # и мелочь вокруг него. Обычным счетам за это время платят до 3 человек.
    # Вывод: за сутки после сбора ушло не меньше 70% денег. В демо-файле уходит 96%. Если ушло
    # от половины до 70%, вывод уже виден, но оценка остаётся средней.
    fan_in_hours: int = 48
    fan_in_senders: int = 5
    cash_out_hours: int = 24
    cash_out_share: float = 0.70
    cash_out_begun: float = 0.50
    cash_out_part: float = 0.05  # переводы мельче 5% сбора выводом не считаем

    # Серия ниже порога: от трёх сумм за сутки, каждая в пределах 3% от круглого порога.
    # В демо-файле такие суммы ниже порога на 0,1–1,4%.
    round_limits: tuple[int, ...] = (
        50_000, 100_000, 200_000, 300_000, 500_000, 1_000_000, 2_000_000, 5_000_000,
    )
    near_limit_share: float = 0.03
    series_hours: int = 24
    series_min: int = 3

    # Переводы подряд: пауза до 15 минут. В демо-файле паузы серий до 5 минут, а в обычном
    # фоне нет ни одной тройки переводов людям даже с паузой до часа.
    night_start: int = 0
    night_end: int = 6
    burst_gap_minutes: int = 15
    night_burst_min: int = 3
    day_burst_min: int = 4
    night_purchases_min: int = 4  # покупки в магазинах: и вместе они на крупную сумму

    # Два города: быстрее пассажирского самолёта.
    max_speed_kmh: float = 900.0
    min_distance_km: float = 100.0

    new_account_days: int = 30

    # Магазин: только получает, платят от 8 разных счетов в 5 и более разных дней, и чаще не крупно.
    merchant_payers: int = 8
    merchant_days: int = 5

    # Зарплатная рассылка: от 8 получателей за 2 часа в дневное время.
    payroll_receivers: int = 8
    payroll_hours: int = 2
    payroll_day: tuple[int, int] = (7, 20)


@dataclass(frozen=True)
class Weights:
    """Веса признаков. От 0.70 признака достаточно для высокого риска."""

    # Схемы из нескольких операций: в обычном фоне демо-файла не встретились ни разу.
    chain: tuple[float, ...] = (0.75, 0.80, 0.85)  # 1, 2, 3 и больше посредников
    chain_possible: float = 0.45  # состав частей предположительный: рядом много посторонних
    split_merge: float = 0.80
    ring: float = 0.80
    fan_in: float = 0.75
    structuring: float = 0.75
    night_burst: float = 0.75
    day_burst: float = 0.45
    collection_equal: float = 0.25  # равные суммы остались на счёте: складчина
    collection_waiting: float = 0.50  # суммы разные, деньги пока на счёте или ушла только часть

    # Необычная сумма: веса соответствуют ступеням amount_steps.
    amount: tuple[float, ...] = (0.20, 0.25, 0.35, 0.72, 0.80)
    amount_to_merchant: tuple[float, ...] = (0.10, 0.15, 0.20, 0.45, 0.45)

    # Город и возраст счёта только усиливают признаки поведения (см. scoring.combine).
    two_cities: float = 0.65
    two_cities_online: float = 0.40  # mobile и web: город мог исказить VPN
    two_cities_pair: float = 0.40  # вторая операция пары, из привычного города
    new_account: float = 0.15

    # Мелочи, которые важны только вместе с другими признаками. Веса такие, чтобы все четыре сразу,
    # вместе с новым счётом, давали 38 баллов: ещё низкий риск. Прибавить 0,05 любому из них уже нельзя.
    night: float = 0.10
    new_recipient: float = 0.10
    near_limit: float = 0.10

    # Роли счетов: активное участие в схеме весит больше, чем получение денег.
    by_role: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({
        roles.MULE: 0.85,
        roles.SPLITTER: 0.85,
        roles.COLLECTOR: 0.85,
        roles.RING_MEMBER: 0.80,
        roles.FINAL: 0.75,
        roles.SERIES_SENDER: 0.75,
        roles.SERIES_RECEIVER: 0.70,
        roles.UNUSUAL_SENDER: 0.72,
        roles.SOURCE: 0.60,
        roles.PAYER: 0.45,
        roles.HOLDER: 0.50,
        roles.NIGHT_RECEIVER: 0.40,
        roles.UNUSUAL_RECEIVER: 0.40,
    }))


@dataclass(frozen=True)
class Config:
    """Полный набор настроек анализа."""

    thresholds: Thresholds = field(default_factory=Thresholds)
    weights: Weights = field(default_factory=Weights)


DEFAULT = Config()
