"""План проверки: время считается честно, а порядок и граница меняют очередь так, как обещано."""

from datetime import timedelta

import pytest
from conftest import NOON

from trace_lite.config import LEVEL_HIGH
from trace_lite.plan import BY_MONEY, BY_RETURN, BY_RISK, ORDERS, build_plan
from trace_lite.quality import SIMPLE, compare_selections, simple_rules

DAY, CHECK = timedelta(hours=8), timedelta(minutes=6)


def test_working_day_on_the_demo_file(demo):
    plan = build_plan(demo, DAY, CHECK)
    assert (len(plan.done), len(plan.steps)) == (13, 27)
    assert plan.needed == timedelta(hours=10, minutes=36)
    assert plan.share == pytest.approx(0.68, abs=0.005)


def test_operation_from_two_cases_is_checked_once(demo):
    plan = build_plan(demo, DAY, CHECK)
    different = {item.id for step in plan.steps for item in step.task.case.transfers}
    assert sum(step.operations for step in plan.steps) == len(different)
    assert plan.needed == len(different) * CHECK


@pytest.mark.parametrize("order", ORDERS)
def test_overlapping_cases_share_time_and_money(book, order):
    """150 000 пришли и ушли тремя переводами ниже порога: два дела, но четыре операции и одни и те же деньги."""
    book.pay(NOON, "P01", "HUB", 150_000)
    for k in range(3):
        book.pay(NOON + timedelta(minutes=10 + 10 * k), "HUB", f"A{k}", 49_900)
    plan = build_plan(book.analyze(), DAY, CHECK, order)
    assert {step.task.case.name for step in plan.steps} == {"Цепочка посредников", "Серия ниже порога"}
    assert plan.needed == 4 * CHECK
    assert plan.amount == 150_000
    assert plan.share == 1
    assert [step.amount for step in plan.steps] == sorted(step.amount for step in plan.steps)


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("hours", [0, 1, 5, 8, 40])
def test_plan_fits_the_time_and_loses_no_case(demo, order, hours):
    plan = build_plan(demo, timedelta(hours=hours), CHECK, order)
    assert plan.spent <= plan.available
    assert [*plan.done, *plan.later] == list(plan.steps)
    assert not plan.later or plan.later[0].spent > plan.available
    assert {step.task.case.id for step in plan.steps} == {
        scheme.id for scheme in demo.schemes if demo.riskiest(scheme).score >= LEVEL_HIGH}


def test_orders_differ_in_what_comes_first(demo):
    plans = {order: build_plan(demo, DAY, CHECK, order) for order in ORDERS}
    scores = [step.task.score for step in plans[BY_RISK].steps]
    amounts = [step.task.case.amount for step in plans[BY_MONEY].steps]
    assert scores == sorted(scores, reverse=True)
    assert amounts == sorted(amounts, reverse=True)
    assert plans[BY_RETURN].share > plans[BY_MONEY].share > plans[BY_RISK].share
    assert plans[BY_RISK].confidence > plans[BY_RETURN].confidence


@pytest.mark.parametrize("border", [40, LEVEL_HIGH, 90])
def test_every_operation_above_the_border_is_in_the_plan(demo, border):
    plan = build_plan(demo, DAY, CHECK, border=border)
    planned = {item.id for step in plan.steps for item in step.task.case.transfers}
    assert {item for item, found in demo.transfers.items() if found.score >= border} <= planned
    assert all(step.task.score >= border for step in plan.steps)


def test_calm_file_needs_no_time(book):
    plan = build_plan(book.analyze(), DAY, CHECK)
    assert not plan.steps
    assert (plan.needed, plan.share, plan.confidence) == (timedelta(), 0, 0)


def test_higher_border_gives_fewer_alarms_and_misses_more():
    found = compare_selections(range(1, 4))
    borders = sorted(border for border in found if border != SIMPLE)
    assert [found[border].alarms for border in borders] == sorted(
        (found[border].alarms for border in borders), reverse=True)
    assert found[borders[0]].recall > found[borders[-1]].recall
    assert found[borders[0]].precision < found[borders[-1]].precision


def test_simple_rules_make_much_more_work():
    found = compare_selections(range(1, 4))
    simple, ours = found[SIMPLE], found[LEVEL_HIGH]
    assert simple.checks > 2 * ours.checks
    assert simple.wasted > 10 * ours.wasted
    assert simple.recall < ours.recall


def test_simple_rules_alarm_on_any_single_reason(book):
    night = book.pay(NOON.replace(hour=2), "P01", "P02", 9_000)
    large = book.pay(NOON, "P03", "P04", 900_000)
    calm = book.pay(NOON, "P05", "P06", 9_000)
    alarms = simple_rules(book.analyze().transactions)
    assert {night, large} <= alarms
    assert calm not in alarms


def test_checked_cases_leave_the_plan(demo):
    before = build_plan(demo, DAY, CHECK)
    first = before.steps[0]
    after = build_plan(demo, DAY, CHECK, checked={first.task.case.id})
    assert len(after.steps) == len(before.steps) - 1
    assert first.task.case not in [step.task.case for step in after.steps]
    assert after.needed == before.needed - first.operations * CHECK
