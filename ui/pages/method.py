"""Страница «Метод»: из чего складывается оценка, насколько она точна и где ошибается."""

from collections import Counter
from collections.abc import Sequence

import pandas as pd
import streamlit as st

from trace_lite import codes, text
from trace_lite.analysis import Analysis
from trace_lite.config import DEFAULT, LEVEL_HIGH, LEVEL_MEDIUM
from trace_lite.opinion import model
from trace_lite.quality import Quality
from trace_lite.scoring import Assessment, Signal, combine
from ui import charts, state, style
from ui.widgets import numbers_table

LIMITS, WEIGHTS = DEFAULT.thresholds, DEFAULT.weights
SMALL = (WEIGHTS.night, WEIGHTS.new_recipient, WEIGHTS.near_limit, WEIGHTS.new_account)


def percent(share: float) -> str:
    return text.percent(share)


def weight(values: float | Sequence[float]) -> str:
    """Вес признака или его границы: 0,75–0,85."""
    values = values if isinstance(values, Sequence) else (values,)
    ends = dict.fromkeys((min(values), max(values)))
    return "–".join(f"{value:.2f}".replace(".", ",") for value in ends)


# --- Формула ------------------------------------------------------------------------------------


def formula(analysis: Analysis) -> None:
    """Как веса превращаются в оценку, на примере самой рискованной операции."""
    item_id, found = max(
        analysis.transfers.items(), key=lambda pair: (len(pair[1].signals) > 1, pair[1].score))
    item = analysis.ledger.by_id[item_id]
    style.lead("У каждого признака есть вес. Он показывает, какую долю оставшегося пути до 100 проходит признак. "
               "Один сильный признак сразу даёт высокий риск, а одних мелких признаков для него мало.")
    if not found.signals:
        return
    with st.container(key="numbers_steps"):
        st.table(steps(found).style.hide(axis="index"))
    style.note(f"Пример из открытого файла: операция {item_id}, {text.money(item.amount)}. "
               f"После округления получилось {found.score}.")


def steps(found: Assessment) -> pd.DataFrame:
    """Путь от 0 до оценки по шагам."""
    rows, score = [], 0.0
    for signal in found.signals:
        added = (100 - score) * signal.weight
        rows.append((signal.name, weight(signal.weight), decimal(100 - score), f"+{decimal(added)}",
                     decimal(score + added)))
        score += added
    return pd.DataFrame(rows, columns=["Признак", "Вес", "Оставалось до 100", "Прибавил", "Стало"])


def decimal(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",")


# --- Признаки -----------------------------------------------------------------------------------


def rules(analysis: Analysis) -> list[tuple[str, str, str]]:
    """Код признака, условие словами и вес. Числа берутся из настроек, по которым считается оценка."""
    large = text.money(analysis.ledger.large_from(LIMITS))
    near = percent(LIMITS.near_limit_share)
    steps_up = ", ".join(f"{step:.0f}" for step in LIMITS.amount_steps)
    return [
        (codes.CHAIN, f"Счёт получил от {large} и за {LIMITS.transit_minutes} минут отправил дальше не меньше "
                      f"{percent(LIMITS.transit_keep)}, одной суммой или частями. Посторонние переводы того же часа "
                      "в цепочку не входят", weight(WEIGHTS.chain)),
        (codes.SPLIT_MERGE, "Сумму разделили на части, и части сошлись на одном счёте", weight(WEIGHTS.split_merge)),
        (codes.RING, f"Деньги обошли от 3 до {LIMITS.ring_max_steps} счетов и вернулись отправителю. Каждый следующий "
                     f"перевод сделан не позже чем через {LIMITS.ring_hours} часа после предыдущего, на каждом шаге "
                     f"сохранилось не меньше {percent(LIMITS.ring_keep)}", weight(WEIGHTS.ring)),
        (codes.FAN_IN, f"От {LIMITS.fan_in_senders} отправителей за {LIMITS.fan_in_hours} часов, ни один не дал больше "
                       "половины, и не позже суток после последнего перевода ушло не меньше "
                       f"{percent(LIMITS.cash_out_share)} собранного. "
                       "Вывод, начатый ещё во время сбора, тоже считается. Если ушло от "
                       f"{percent(LIMITS.cash_out_begun)} до {percent(LIMITS.cash_out_share)}, вес "
                       f"{weight(WEIGHTS.collection_waiting)}", weight(WEIGHTS.fan_in)),
        (codes.STRUCTURING, f"От {LIMITS.series_min} переводов за сутки, каждый до {near} ниже круглого порога",
         weight(WEIGHTS.structuring)),
        (codes.NIGHT_BURST, f"Ночью подряд от {LIMITS.night_burst_min} получателей, пауза до "
                            f"{LIMITS.burst_gap_minutes} минут. Или от {LIMITS.night_purchases_min} покупок в "
                            f"магазинах, вместе от {large}", weight(WEIGHTS.night_burst)),
        (codes.AMOUNT, f"Сумма в {steps_up} раз выше обычной для счёта. Обычная сумма: медиана остальных операций "
                       "отправителя без операций того же дела, а если их меньше "
                       f"{LIMITS.own_history_min}, медиана файла. Для покупки в магазине вес "
                       f"{weight(WEIGHTS.amount_to_merchant)}", weight(WEIGHTS.amount)),
        (codes.TWO_CITIES, f"Между двумя платежами пришлось бы двигаться быстрее {LIMITS.max_speed_kmh:.0f} км/ч. "
                           "Без признаков поведения выше 69 не поднимает",
         weight((WEIGHTS.two_cities_online, WEIGHTS.two_cities))),
        (codes.DAY_BURST, f"Днём подряд от {LIMITS.day_burst_min} получателей", weight(WEIGHTS.day_burst)),
        (codes.COLLECTION, "Много отправителей, но за сутки после сбора дальше ушло меньше половины",
         weight((WEIGHTS.collection_equal, WEIGHTS.collection_waiting))),
        (codes.NEW_ACCOUNT, f"Счёту до {LIMITS.new_account_days} дней, а сумма от {large}. Без признаков поведения "
                            "выше 69 не поднимает", weight(WEIGHTS.new_account)),
        (codes.NEW_RECIPIENT, f"Первый перевод получателю, и сумма сразу от {LIMITS.amount_steps[1]:.0f} обычных",
         weight(WEIGHTS.new_recipient)),
        (codes.NIGHT, f"Операция до {LIMITS.night_end} утра", weight(WEIGHTS.night)),
        (codes.NEAR_LIMIT, f"Одна сумма до {near} ниже круглого порога", weight(WEIGHTS.near_limit)),
    ]


def features(analysis: Analysis) -> None:
    """Все признаки, их условия, веса и сколько раз они сработали."""
    fired = Counter(signal.code for found in analysis.transfers.values() for signal in found.signals)
    st.subheader("Какие признаки мы ищем")
    with st.container(key="rules"):
        st.table(pd.DataFrame([
            (codes.NAMES[code], condition, value, "наша" if code in codes.OWN_IDEAS else "", fired[code])
            for code, condition, value in rules(analysis)
        ], columns=["Признак", "Когда срабатывает", "Вес", "Чья идея", "Операций"]).set_index("Признак"))
    style.note(f"Признака с весом от {weight(LEVEL_HIGH / 100)} достаточно для высокого риска, поэтому схемы весят "
               "больше. Точное число здесь не решает: мы давали всем схемам общий вес от 0,70 до 0,95, и список из "
               "102 операций не менялся. Все пороги и веса лежат в одном файле trace_lite/config.py.")


def small_signs() -> None:
    """Почему у мелких признаков маленький вес и почему он именно такой."""
    st.subheader("Почему мелкие признаки весят мало")
    left, right = st.columns([5, 4], gap="large")
    with left:
        style.paragraphs([
            ("По одному они ничего не доказывают.",
             "Ночью платят и честные люди. На наших проверочных месяцах почти 800 операций имели только один "
             "мелкий признак, и ни одна из них не была подозрительной."),
            ("Вместе они тоже остаются в низком риске.",
             f"Общий вклад всех четырёх не больше {together(SMALL)} баллов, а средний риск начинается с "
             f"{LEVEL_MEDIUM}. Поэтому больше веса им дать нельзя: прибавьте любому из них 0,05, и граница будет "
             "пройдена."),
            ("Они уточняют порядок.",
             f"Если сумма в 10 раз выше обычной, оценка {together(WEIGHTS.amount[3:4])}. Если это ещё и ночной "
             f"перевод новому получателю, то {together((WEIGHTS.amount[3], WEIGHTS.night, WEIGHTS.new_recipient))}, "
             "и операция поднимается в очереди."),
            ("От точного веса список почти не зависит.",
             "Мы обнуляли эти веса и увеличивали их до трёх раз: список из 102 операций не изменился ни разу."),
        ])
    with right:
        numbers_table("signs", ("Признак", "Вес", "У честных", "У подозрительных"), [
            (codes.NAMES[codes.NIGHT], weight(WEIGHTS.night), "2,9%", "8,4%"),
            (codes.NAMES[codes.NEW_RECIPIENT], weight(WEIGHTS.new_recipient), "0,9%", "38%"),
            (codes.NAMES[codes.NEAR_LIMIT], weight(WEIGHTS.near_limit), "0,1%", "4,2%"),
            (codes.NAMES[codes.NEW_ACCOUNT], weight(WEIGHTS.new_account), "0,1%", "19%"),
        ])
        style.note("Какая часть операций имеет этот признак. Новый получатель и новый счёт у подозрительных "
                   "встречаются намного чаще, но почти всегда вместе с необычной суммой: она уже дала свои баллы. "
                   "Повторить расчёт: python -m research.weights")


def together(weights: Sequence[float]) -> int:
    """Оценка операции, у которой сработали признаки с такими весами."""
    return combine(Signal("", value, "") for value in weights)


# --- Собственные идеи ---------------------------------------------------------------------------

IDEAS = {
    codes.RING: (
        "Сумма обошла несколько счетов и вернулась к отправителю. Платить за товар таким путём незачем, "
        "а вот создать видимость оборота или запутать след можно.",
        "Простые правила видят каждый перевод отдельно и не замечают, что деньги вернулись. К тому же паузы здесь "
        "доходят до нескольких часов, а счета старые."),
    codes.SPLIT_MERGE: (
        "Сумму раздробили, провели через разные счета и снова собрали на одном. Честному переводу такой путь "
        "не нужен: он прячет размер суммы.",
        "Правило «получил и сразу отправил дальше» ждёт на выходе одну большую сумму, а здесь их несколько."),
    codes.TWO_CITIES: (
        "Одним счётом заплатили в двух городах, между которыми за это время не долететь. Значит, платит кто-то "
        "ещё: например, копией карты.",
        "Суммы небольшие, время дневное, поэтому другие правила молчат. Сам город ничего не значит, важна скорость."),
}


def ideas(analysis: Analysis) -> None:
    """Три собственных признака: почему это подозрительно и что они нашли в файле."""
    st.subheader("Три признака, которые мы придумали сами")
    for column, (code, (why, blind)) in zip(st.columns(3, gap="large"), IDEAS.items()):
        found = [scheme for scheme in analysis.schemes if scheme.kind == code]
        with column:
            st.markdown(f"**{codes.NAMES[code]}**")
            style.html(f"<p>{why}</p><p>{blind}</p>")
            if not found:
                style.note("В открытом файле таких операций нет.")
                continue
            style.note("Нашлось в файле: " + "; ".join(
                ", ".join(item.id for item in scheme.transfers) for scheme in found[:4]) + ".")
            if st.button("Показать на графе", key=f"idea_{code}", icon=":material/account_tree:"):
                state.show_case(found[0].id)
                st.switch_page("ui/pages/graph.py")


# --- Пороги -------------------------------------------------------------------------------------


def borders() -> None:
    """Почему границы стоят именно здесь: что показал демо-файл."""
    st.subheader("Почему границы стоят именно здесь")
    style.lead("Мы измерили, как ведут себя обычные счета демо-файла, и поставили каждую границу "
               "в пустом промежутке между обычным и необычным.")
    with st.container(key="borders"):
        st.table(pd.DataFrame([
            ("Во сколько раз сумма выше обычной для счёта", "до 6,8", "от 12,7", f"{LIMITS.amount_steps[3]:.0f}"),
            ("Сколько человек платят счёту за двое суток", "до 3", "11", str(LIMITS.fan_in_senders)),
            ("Сколько минут посредник держит деньги", "так не делают", "до 37", str(LIMITS.transit_minutes)),
            ("Сколько посредник оставляет себе", "так не делают", "до 6%", percent(1 - LIMITS.transit_keep)),
            ("Насколько суммы в серии ниже круглого порога", "серий нет", "0,1–1,4%", percent(LIMITS.near_limit_share)),
            ("Пауза между ночными переводами", "серий нет", "до 5 минут", f"{LIMITS.burst_gap_minutes} минут"),
        ], columns=["Что измерили", "Обычные счета", "Найденные схемы", "Наша граница"]).set_index("Что измерили"))
    style.note("Потом мы сдвинули 30 порогов по одному, всего 87 раз. Список из 102 операций изменился 4 раза и терял "
               "не больше 3 операций. Повторить проверку: python -m research.thresholds")
    if st.button("Сдвинуть пороги самому", icon=":material/tune:"):
        state.show_thresholds()
        st.switch_page("ui/pages/trial.py")


# --- Качество -----------------------------------------------------------------------------------


def quality() -> None:
    """Точность и полнота на своих данных с известными ответами."""
    measured = state.quality()
    st.subheader("Насколько системе можно верить")
    style.lead("Ответы к демо-файлу есть только у жюри, поэтому точность на нём мы не знаем. Мы придумали 20 месяцев "
               "операций, в которых заранее известно, где схема, а где честный перевод, и не трогали их, "
               "пока подбирали пороги.")
    style.facts([
        ("Из 100 тревог верны", decimal(100 * measured.precision)),
        ("Из 100 подозрительных найдено", decimal(100 * measured.recall)),
        ("Операций проверено", text.number(measured.operations)),
        ("Из них подозрительных", text.number(measured.suspicious)),
        ("Ложных тревог", text.number(measured.wrong)),
    ])
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown("**Какую долю операций каждой схемы система нашла**")
        st.plotly_chart(charts.quality_figure(measured.by_kind, is_phone=state.is_phone()), theme=None, key="quality",
                        config={"displayModeBar": False})
    with right:
        st.markdown("**Кого система подозревала зря**")
        st.table(measured.false_alarms.set_axis(["Что было на самом деле", "Тревог"], axis="columns")
                 .set_index("Что было на самом деле"))
    rare_fraud(measured)


def rare_fraud(measured: Quality) -> None:
    """Как изменится доля верных тревог, если обмана намного меньше, чем в наших месяцах."""
    left, right = st.columns([3, 2], gap="large", vertical_alignment="bottom")
    share = measured.suspicious / measured.operations
    with left:
        st.markdown("**А если обмана в файле намного меньше?**")
        numbers_table("rare", ("Подозрительных операций в файле", "Тревог на 1000 операций", "Из 100 тревог верны"), [
            (name, decimal(alarms), decimal(100 * right))
            for name, (right, alarms) in (
                (f"{percent(share)}, как в наших месяцах", measured.if_fraud_is(share)),
                ("1%", measured.if_fraud_is(0.01)),
                ("0,1%", measured.if_fraud_is(0.001)),
            )
        ])
    with right:
        style.paragraphs([(
            f"Из 1000 честных операций система зря подозревает {decimal(1000 * measured.false_rate)}.",
            "Чем реже обман, тем больше среди тревог честных людей. Поэтому тревога означает только «проверить». "
            "Зато проверять приходится несколько операций из тысячи, а не весь файл.")])


# --- Второе мнение ------------------------------------------------------------------------------

FILE_LENGTHS = (  # печатает python -m research.train
    ("Месяц", "96", "99", "47"),
    ("Неделя", "71", "99", "6"),
    ("3 дня", "46", "98", "2"),
    ("1 день", "62", "97", "2"),
)


def second_opinion(file: state.Opened) -> None:
    """Обученная модель рядом с правилами: чем она помогает и почему оценку ставит не она."""
    st.subheader("Второе мнение обученной модели")
    style.lead("Оценку ставят правила: её можно проверить на бумаге. Рядом работает модель, которая наших правил не "
               "знает. Это сто деревьев решений, и учились они на других выдуманных месяцах с известными ответами. "
               "Оценку модель не меняет, а только говорит, согласна ли она с тревогой.")
    left, right = st.columns([5, 4], gap="large")
    with left:
        st.markdown("**Сколько тревог из 100 оказались верными**")
        numbers_table("opinion", ("Файл за", "Все тревоги", "Модель согласна", "Модель сомневается"), FILE_LENGTHS)
        style.note("Те же 20 проверочных месяцев, целиком и разрезанные на короткие файлы. Повторить обучение и "
                   "проверку: python -m research.train")
        style.note(agreement(file))
    with right:
        style.paragraphs([
            ("В коротком файле не хватает истории.",
             "Мастеру каждый день платят разные люди, а вечером он переводит выручку. За месяц видно, что это его "
             "работа, а за три дня это выглядит как сбор денег. Модель почти все такие тревоги узнаёт, и эти дела "
             "стоят в конце очереди."),
            ("На что она смотрит.",
             f"Больше всего на сумму: на ней держится {percent(sum(list(model().importance.values())[:3]))} решений. "
             "Потом на то, как часто счёт отправляет деньги, сколько людей платят получателю и куда деньги ушли "
             "дальше."),
            ("Чего она не видит.",
             "Возраст счёта и канал в неё не попадают, а город только как скорость между двумя оплатами."),
        ])


def agreement(file: state.Opened) -> str:
    """Что модель думает о тревогах открытого файла."""
    opinion = file.analysis.opinion
    if not opinion.alarms:
        return f"В файле {file.name} тревог нет."
    every, doubts = text.number(len(opinion.alarms)), sorted(opinion.doubts)
    if not doubts:
        return f"В файле {file.name} модель согласна со всеми тревогами, их {every}."
    count = text.plural(len(doubts), "тревоге", "тревогах", "тревогах")
    some = ", ".join(doubts[:3]) + (" и других" if len(doubts) > 3 else "")
    return f"В файле {file.name} модель сомневается в {count} из {every}: {some}."


# --- Ограничения и этика ------------------------------------------------------------------------


def boundaries() -> None:
    """Где система ошибается и чего она намеренно не делает."""
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Где система ошибается")
        st.markdown(
            "- **Аренда.** Родители прислали студенту 120 000 ₸, через 40 минут он заплатил хозяину. "
            "Для системы это цепочка с посредником.\n"
            "- **Машина.** Человек купил её у частного лица. Сумма в сотни раз выше обычной, и по одному "
            "переводу честную покупку от обмана не отличить.\n"
            "- **Медленный сбор.** Если деньги вывели позже чем через сутки, система не увидит быстрого вывода, и "
            f"оценка может остаться средней. Сбор меньше чем с {LIMITS.fan_in_senders} человек она не заметит.\n"
            "- **Части среди посторонних переводов.** Если деньги ушли частями, а чужих переводов в тот же час больше "
            f"{percent(LIMITS.transit_strangers)} суммы, состав цепочки остаётся предположением, и оценка может "
            "остаться средней.\n"
            "- **Чужой перевод почти на ту же сумму.** Если он прошёл через посредника в тот же час, система может "
            "принять его за продолжение цепочки. Рядом с тысячей спрятанных схем высокий риск по ошибке получили "
            "3,6% посторонних переводов.\n"
            "- **Два города при обычных суммах** останутся в среднем риске: одной скорости мало, чтобы подозревать "
            "человека. Такие дела собраны в разделе «Уточнить».")
    with right:
        st.subheader("Чего система не делает")
        st.markdown(
            "- Не блокирует счета и не называет людей виновными. Аналитик может только отметить дело для проверки.\n"
            "- Не судит по городу, каналу и возрасту счёта: без признаков поведения они не поднимают оценку выше 69.\n"
            "- Не ставит высокий риск тем, кто мог пострадать, только за то, что через них прошла схема. Если счёт "
            "отправил необычную сумму, риск высокий, но рядом стоит пояснение: владельца сначала стоит предупредить.\n"
            "- Не работает с именами и картами, только с условными номерами счетов. В нейросеть уходят посчитанные "
            "признаки и несколько операций счёта, а номера в них заменены.")


file = state.opened_or_demo()
st.title("Как считается оценка")
formula(file.analysis)
features(file.analysis)
small_signs()
ideas(file.analysis)
borders()
quality()
second_opinion(file)
boundaries()
