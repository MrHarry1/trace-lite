"""Граф: направление денег, соседи на 1–2 шага, группы счетов, подписи на рисунке."""

from datetime import timedelta
from itertools import combinations

from conftest import NOON

from trace_lite.codes import CHAIN, FAN_IN, RING, SPLIT_MERGE
from trace_lite.config import HIGH
from trace_lite.network import (
    account_view,
    group_view,
    network_view,
    risk_groups,
    scheme_view,
)
from trace_lite.roles import MERCHANT
from trace_lite.trial import plots, run
from ui import captions
from ui.network_figures import account_figure, group_figure, network_figure, scheme_figure


def test_arrows_go_from_sender_to_receiver(demo):
    graph = network_view(demo).graph
    item = demo.ledger.by_id["T000433"]
    assert item in graph.edges[item.sender, item.receiver]["transfers"]
    assert sum(data["amount"] for _, _, data in graph.edges(data=True)) == demo.transactions["amount"].sum()


def test_chain_is_drawn_from_left_to_right(demo):
    for scheme in demo.schemes:
        if scheme.kind == CHAIN:
            view = scheme_view(demo, scheme)
            assert all(view.positions[item.sender][0] < view.positions[item.receiver][0] for item in scheme.transfers)


def test_ring_is_drawn_in_a_circle(demo):
    ring = next(scheme for scheme in demo.schemes if scheme.kind == RING)
    radius = {round(x * x + y * y, 6) for x, y in scheme_view(demo, ring).positions.values()}
    assert radius == {1.0}


def test_neighbours_of_an_account(demo):
    one, two = account_view(demo, "ACC0108", 1), account_view(demo, "ACC0108", 2)
    assert set(one.positions) == {"ACC0127", "ACC0108", "ACC0216"}
    assert set(two.positions) == {"ACC0214", "ACC0127", "ACC0108", "ACC0216", "ACC0060"}
    assert one.positions["ACC0127"][0] < one.positions["ACC0108"][0] < one.positions["ACC0216"][0]


def test_neighbour_who_paid_and_received_is_followed_both_ways(demo):
    """ACC0125 и получал от ACC0119, и платил ему. Его собственные получатели тоже соседи на два шага."""
    view = account_view(demo, "ACC0119", 2)
    paid = {item.receiver for item in demo.ledger.outgoing["ACC0125"] if demo.roles[item.receiver] != MERCHANT}
    assert {"ACC0005", "ACC0089"} <= paid <= set(view.positions)
    alone = [name for name in view.graph if not view.graph.degree(name)]
    assert not alone


def test_shops_are_shown_on_request(demo):
    account = "ACC0214"
    shops = {name for name, role in demo.roles.items() if role == MERCHANT}
    assert not shops & set(account_view(demo, account, 1).positions)
    assert shops & set(account_view(demo, account, 1, with_shops=True).positions)


def test_every_account_can_be_drawn(demo):
    for account in demo.accounts:
        view = account_view(demo, account, 2, with_shops=True)
        assert view.positions[account] == (0.0, 0.0)
        assert set(view.graph) == set(view.positions)


def test_groups_cover_every_risky_account_once(demo):
    groups = risk_groups(demo)
    accounts = [account for group in groups for account in group.accounts]
    risky = {name for item in demo.ledger.transfers if demo.transfers[item.id].level == HIGH
             for name in (item.sender, item.receiver)}
    assert len(accounts) == len(set(accounts))
    assert set(accounts) == risky
    assert [group.accounts for group in groups] == [group.accounts for group in risk_groups(demo)]
    assert max(len(group.schemes) for group in groups) >= 3  # одна группа связывает несколько дел
    for group in groups:
        assert set(group_view(demo, group).positions) <= set(group.accounts)


def test_arrow_hints_never_take_a_click_from_an_account(demo):
    figures = [group_figure(group_view(demo, group), demo) for group in risk_groups(demo)]
    figures += [account_figure(account_view(demo, name, 2), name, demo) for name in list(demo.accounts)[::10]]
    for figure in figures:
        *arrows, nodes = figure.data
        places = set(zip(nodes.x, nodes.y))
        assert all(trace.hoverinfo == "skip" or not places & set(zip(trace.x, trace.y)) for trace in arrows)

    # на карте всей сети стрелки идут прямо по узлам, там нажатие достаётся меньшей точке
    *_, hints, dots = network_figure(network_view(demo), demo).data
    assert hints.marker.size > dots.marker.size


def labels(demo, kind, **values):
    """Подписи у стрелок и у счетов на рисунке схемы из «Испытания»."""
    plot = plots(demo)[kind]
    outcome = run(demo, plot, {**plot.start, **values})
    figure = scheme_figure(scheme_view(outcome.analysis, outcome.picture), outcome.picture, outcome.analysis)
    *_, amounts, accounts, _ = figure.data
    return amounts.text, accounts.text


def test_labels_take_two_lines_when_there_are_many_columns(demo):
    """Иначе в узком окне соседние суммы налезают друг на друга."""
    short, _ = labels(demo, CHAIN, middle=1)
    long, _ = labels(demo, CHAIN, middle=2)
    assert len(short) == 2 and not any("<br>" in label for label in short)
    assert len(long) == 3 and all("<br>" in label for label in long)


def test_crowded_arrows_carry_no_amounts(demo):
    """Когда частей много, суммы стоят у счетов или остаются только в таблице."""
    arrows, accounts = labels(demo, SPLIT_MERGE, parts=3)
    assert len(arrows) == 7
    arrows, accounts = labels(demo, SPLIT_MERGE, parts=4)
    assert len(arrows) == 1 and sum("₸" in label for label in accounts) == 4
    arrows, accounts = labels(demo, SPLIT_MERGE, parts=8)
    assert len(arrows) == 1 and not any("₸" in label for label in accounts)


def test_captions_of_neighbours_never_cover_each_other(demo):
    """На самом узком рисунке у каждого шестого счёта: подпись не задевает соседние подписи и чужие узлы."""
    for account in list(demo.accounts)[::6]:
        figure = account_figure(account_view(demo, account, 2), account, demo)
        nodes, (left, right), (bottom, top) = figure.data[-1], figure.layout.xaxis.range, figure.layout.yaxis.range
        across, row = captions.NARROW / (right - left), (figure.layout.height - 16) / (top - bottom)
        points = [(x * across, -y * row) for x, y in zip(nodes.x, nodes.y)]
        texts = [captions.frame(point, caption, place, name == account) for point, caption, place, name
                 in zip(points, nodes.text, nodes.textposition, nodes.customdata)]
        assert not any(captions.overlap(one, other) for one, other in combinations(texts, 2)), account
        reach = captions.NODE / 2
        circles = [(x - reach, y - reach, x + reach, y + reach) for x, y in points]
        assert not any(captions.overlap(one, other) for index, one in enumerate(texts)
                       for other in circles[:index] + circles[index + 1:]), account


def test_two_withdrawals_are_signed_at_the_receivers(book):
    """Стрелки двух выводов расходятся рядом с подписью сборщика, поэтому суммы стоят у получателей."""
    for hour in range(7):
        book.pay(NOON + timedelta(hours=hour), f"P{hour:02}", "HUB", 30_000 + 1_000 * hour)
    book.pay(NOON + timedelta(hours=8), "HUB", "END1", 120_000)
    book.pay(NOON + timedelta(hours=9), "HUB", "END2", 100_000)
    analysis = book.analyze()
    case = next(scheme for scheme in analysis.schemes if scheme.kind == FAN_IN)
    *_, amounts, accounts, _ = scheme_figure(scheme_view(analysis, case), case, analysis).data
    signed = dict(zip(accounts.customdata, accounts.text))
    assert not amounts.text
    assert "120" in signed["END1"] and "20:00" in signed["END1"] and "100" in signed["END2"]
