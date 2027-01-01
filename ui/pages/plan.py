"""Страница «План»: с чего начать, что изменится от настроек и сколько времени это экономит."""

from collections import Counter
from collections.abc import Collection, Sequence
from datetime import timedelta

import pandas as pd
import streamlit as st

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.config import LEVEL_HIGH
from trace_lite.plan import BY_RISK, ORDERS, Plan, Step, build_plan
from trace_lite.quality.effect import BORDERS, SIMPLE, simple_rules
from ui import charts, state, style
from ui.widgets import ask_for_file, numbers_table, with_risk_colors

HOURS, MINUTES, HOUR_COST = 8, 6, 5_600
NOTICEABLE = 0.01  # разница в доле денег, о которой стоит говорить


def settings() -> tuple[timedelta, timedelta, str, int]:
    """Сколько есть времени, сколько уходит на операцию, с чего начинать и какие дела брать."""
    hours_place, minutes_place, order_place, border_place = st.columns([2, 2, 4, 3], vertical_alignment="bottom")
    hours = hours_place.number_input("Часов на проверку", 1, 999, **state.keep_value("plan_hours", HOURS))
    minutes = minutes_place.number_input(
        "Минут на одну операцию", 1, 240, **state.keep_value("plan_minutes", MINUTES),
        help="По опросу MRC Global Fraud Survey ручная проверка одной операции занимает в среднем 5,6 минуты. "
             "Поставьте время своей команды.")
    order = order_place.segmented_control("В каком порядке", ORDERS, **state.keep("plan_order", list(ORDERS)))
    border = border_place.segmented_control(
        "Брать дела с оценкой от", sorted(BORDERS), **state.keep("plan_border", BORDERS))
    return timedelta(hours=hours), timedelta(minutes=minutes), order or BY_RISK, border or LEVEL_HIGH


# --- План на это время --------------------------------------------------------------------------


def headline(plan: Plan, checked: int) -> None:
    """Главный вывод: сколько дел помещается в это время."""
    hours = text.plural(round(plan.available.total_seconds() / 3600), "час", "часа", "часов")
    if not plan.steps:
        st.title("Проверять больше нечего" if checked else "Проверять пока нечего")
        style.lead("Дел с такой оценкой не осталось." if checked else
                   "Дел с такой оценкой в файле нет. Выберите другую границу или откройте другой файл.")
    elif not plan.later:
        st.title(f"За {hours} вы успеете проверить всё")
        style.lead(f"{text.plural(len(plan.steps), 'дело займёт', 'дела займут', 'дел займут')} "
                   f"{text.work_time(plan.needed)}.")
    else:
        st.title(f"За {hours} вы проверите {len(plan.done)} из {text.plural(len(plan.steps), 'дела', 'дел', 'дел')}")
        style.lead(f"Это {text.percent(plan.share)} денег, которые вошли в подозрительные дела: "
                   f"{text.money_short(plan.covered)} из {text.money_short(plan.amount)}. "
                   f"На все дела нужно {text.work_time(plan.needed)}.")
    if checked:
        style.note(f"Уже проверено дел: {checked}. В план они не входят.")


def scenarios(plans: dict[str, Plan], chosen: str) -> None:
    """Три порядка проверки рядом и вывод: какой выбрать и почему."""
    numbers_table("orders", ("Порядок", "Дел", "Денег", "Средняя оценка"), [
        (order, len(plan.done), text.percent(plan.share), round(plan.confidence)) for order, plan in plans.items()
    ])
    style.note("Отдача дела: сумма, умноженная на риск и делённая на время проверки.")
    plan = plans[chosen]
    if not plan.later:
        style.paragraphs([("Времени хватает на всё.", "Порядок не важен: вы посмотрите все дела.")])
        return
    if not any(one.done for one in plans.values()):
        style.paragraphs([("За это время не закончить ни одного дела.",
                           f"На первое нужно {text.work_time(plan.steps[0].spent)}.")])
        return
    best = max(plans, key=lambda order: plans[order].share)
    work, money = 1 - plans[best].spent / plan.needed, 1 - plans[best].share
    rest = (f"Подождут {text.plural(len(plans[best].later), 'дело', 'дела', 'дел')}: в них {text.percent(work)} "
            f"работы{', но только' if money < work else ' и'} {text.percent(money)} денег.")
    if plans[best].share - plan.share >= NOTICEABLE:
        advice = (f"Совет: выберите порядок «{best}».",
                  f"За то же время проверите {text.percent(plans[best].share)} денег вместо "
                  f"{text.percent(plan.share)}. {rest}")
    else:
        advice = ("Этот порядок закрывает больше всего денег.", rest)
    sure = plans[BY_RISK]
    style.paragraphs([
        advice,
        *([(f"Если важнее уверенность, оставьте «{BY_RISK}»." if chosen == BY_RISK else
            f"Если важнее уверенность, выберите «{BY_RISK}».",
            f"Средняя оценка проверенных дел {round(sure.confidence)} вместо {round(plans[best].confidence)}.")]
          if round(sure.confidence) > round(plans[best].confidence) else []),
        ("Чтобы успеть всё,", f"добавьте {text.work_time(plan.needed - plan.available)}."),
    ])


def kinds(steps: Sequence[Step]) -> str:
    """Виды дел и их число: необычная сумма 7, два города 4."""
    return ", ".join(f"{name.lower()}{text.NBSP}{count}"
                     for name, count in Counter(step.task.case.name for step in steps).most_common())


def queue(plan: Plan) -> None:
    """Дела по порядку. Серым показаны те, на которые времени не хватит."""
    st.subheader("Дела по порядку")
    style.note((f"Подождут: {kinds(plan.later)}. " if plan.later else "")
               + "Нажмите на строку, чтобы открыть дело на графе.")
    is_done = [step.spent <= plan.available for step in plan.steps]
    table = pd.DataFrame({
        "Успеете": ["да" if fits else "нет" for fits in is_done],
        "Риск": [step.task.score for step in plan.steps],
        "Дело": [step.task.case.name for step in plan.steps],
        "Сумма, ₸": [step.task.case.amount for step in plan.steps],
        "Операций": [step.operations for step in plan.steps],
        "Закончите через": [text.work_time(step.spent) for step in plan.steps],
        "Что случилось": [step.task.case.story for step in plan.steps],
    })
    gray = table.columns.drop("Риск")
    picked = st.dataframe(
        with_risk_colors(table, "Риск", "Сумма, ₸").apply(
            lambda row: ["" if is_done[row.name] else f"color: {style.MUTED}"] * len(row), axis=1, subset=gray),
        hide_index=True, key="plan_table", height=min(620, 38 + 35 * len(table)),
        on_select="rerun", selection_mode="single-cell",
        column_config={
            "Успеете": st.column_config.TextColumn(width="small"),
            "Что случилось": st.column_config.TextColumn(width="large"),
        })
    if picked.selection.cells:
        state.show_case(plan.steps[picked.selection.cells[0][0]].task.case.id)
        st.switch_page("ui/pages/graph.py")
    st.download_button("Скачать план", table.to_csv(index=False).encode("utf-8-sig"), "trace-lite-plan.csv",
                       "text/csv", icon=":material/download:", on_click="ignore")


# --- Что изменит граница ------------------------------------------------------------------------


def borders(analysis: Analysis, per_operation: timedelta, checked: Collection[str]) -> None:
    """Сколько работы и находок даёт каждая граница оценки."""
    st.subheader("Если сдвинуть границу оценки")
    selections = state.selections()
    plans = {border: build_plan(analysis, timedelta(), per_operation, border=border, checked=checked)
             for border in sorted(BORDERS)}
    left, right = st.columns([5, 4], gap="large")
    with left:
        numbers_table("borders", ("Оценка от", "Дел", "Время", "Верных тревог", "Найдено"), [
            (str(border), len(plan.steps), text.work_time(plan.needed), text.percent(selections[border].precision),
             text.percent(selections[border].recall)) for border, plan in plans.items()
        ])
        style.note("Дела и время посчитаны по открытому файлу. «Верных тревог» и «Найдено» показывают, какая часть "
                   "тревог верна и какая часть подозрительных операций замечена. Они измерены на 20 выдуманных "
                   f"месяцах с известными ответами. Граница {LEVEL_HIGH} взята из условия.")
    with right:
        style.paragraphs([
            (f"С {border}:", border_change(plans[border], plans[LEVEL_HIGH]))
            for border in plans if border != LEVEL_HIGH
        ])


def border_change(plan: Plan, usual: Plan) -> str:
    """Чем список дел с другой границей отличается от обычного."""
    now, before = ({step.task.case.id for step in one.steps} for one in (plan, usual))
    added = [step for step in plan.steps if step.task.case.id not in before]
    gone = [step for step in usual.steps if step.task.case.id not in now]
    if added:
        return (f"на {text.plural(len(added), 'дело', 'дела', 'дел')} больше ({kinds(added)}), "
                f"работа длиннее на {text.work_time(plan.needed - usual.needed)}.")
    if gone:
        return (f"на {text.plural(len(gone), 'дело', 'дела', 'дел')} меньше ({kinds(gone)}), "
                f"работа короче на {text.work_time(usual.needed - plan.needed)}.")
    return "в этом файле ничего не изменится."


# --- Эффект -------------------------------------------------------------------------------------


def effect(analysis: Analysis, per_operation: timedelta) -> None:
    """Сколько времени и денег экономит система по сравнению с простыми правилами."""
    selections = state.selections()
    simple, ours = selections[SIMPLE], selections[LEVEL_HIGH]
    saved = (simple.checks - ours.checks) * per_operation
    st.subheader("Что экономит TRACE Lite на каждых 1000 операций")
    left, right = st.columns([3, 1], gap="large", vertical_alignment="center")
    cost = right.number_input(
        "Час работы аналитика, ₸", 0, 1_000_000, step=100, **state.keep_value("hour_cost", HOUR_COST),
        help="Средняя зарплата в финансах и страховании в III квартале 2026 года: 974 773 ₸ в месяц, это около "
             "5 600 ₸ за час (Бюро национальной статистики). Поставьте свою.")
    with left:
        style.facts([
            ("Время", text.work_time(saved)),
            ("Деньги", text.money(round(saved.total_seconds() / 3600 * cost, -2))),
            ("Меньше проверок", text.percent(1 - ours.checks / simple.checks)),
            ("Меньше лишних", text.percent(1 - ours.wasted / simple.wasted)),
        ])
    numbers_table("effect", ("Способ", "Проверок", "Лишних", "Время", "Найдено"), [
        (name, text.number(checks), text.number(wasted), text.work_time(checks * per_operation), text.percent(found))
        for name, checks, wasted, found in (
            ("Всё подряд", 1000, 1000 * (1 - ours.suspicious / ours.operations), 1),
            (SIMPLE, simple.checks, simple.wasted, simple.recall),
            ("TRACE Lite", ours.checks, ours.wasted, ours.recall),
        )
    ])
    alarms = simple_rules(analysis.transactions)
    high = set(analysis.transactions.loc[analysis.transactions["risk_score"] >= LEVEL_HIGH, "transaction_id"])
    style.note(
        f"Измерено на {text.number(ours.operations)} операциях, к которым мы знаем правильные ответы. Данные выдумали "
        "мы сами, поэтому на настоящих экономия может быть меньше. Простые правила взяты из примеров в условии: "
        "сработало любое, и аналитик проверяет операцию. В открытом файле они подняли бы "
        f"{text.plural(len(alarms), 'тревогу', 'тревоги', 'тревог')} и пропустили бы "
        f"{text.plural(len(high - alarms), 'операцию', 'операции', 'операций')} из нашего списка.")


current = state.opened()
if current is None:
    ask_for_file()
else:
    top = st.container()  # вывод стоит над настройками, но зависит от них
    st.space("small")
    available, per_operation, order, border = settings()
    checked = {scheme.id for scheme in current.analysis.schemes} & state.outcomes().keys()
    plans = {name: build_plan(current.analysis, available, per_operation, name, border, checked) for name in ORDERS}
    with top:
        headline(plans[order], len(checked))
    if plans[order].steps:
        left, right = st.columns([5, 4], gap="large")
        with left:
            st.plotly_chart(charts.plan_figure(plans, order), theme=None, key="plan",
                            config={"displayModeBar": False})
        with right:
            scenarios(plans, order)
        queue(plans[order])
    st.space("small")
    borders(current.analysis, per_operation, checked)
    st.space("small")
    effect(current.analysis, per_operation)
