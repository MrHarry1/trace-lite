"""Требования кейса на демо-файле организаторов: 1000 операций, оценки, причины и цепочки."""

import re

import pytest
from conftest import DEMO

from trace_lite import analyze, load_transactions, roles
from trace_lite.codes import CHAIN, OWN_IDEAS, RING, SPLIT_MERGE, TWO_CITIES
from trace_lite.config import HIGH, LEVEL_HIGH, level_of

HONEST = {  # крупные или частые операции, у которых есть обычное объяснение
    "ACC0094": roles.EMPLOYER,
    "ACC0056": roles.EMPLOYER,
    "ACC0033": roles.EMPLOYER,
}


def test_every_transfer_and_account_is_assessed(demo):
    assert len(demo.transfers) == 1000
    assert len(demo.accounts) == 205
    for found in [*demo.transfers.values(), *demo.accounts.values()]:
        assert isinstance(found.score, int)
        assert 0 <= found.score <= 100
        assert found.level == level_of(found.score)
        assert 1 <= len(found.reasons) <= 3
        assert all(found.reasons)


def test_high_risk_is_a_short_list(demo):
    high = [item for item, found in demo.transfers.items() if found.level == HIGH]
    assert len(high) == 102


def test_high_risk_reasons_contain_numbers(demo):
    for found in [*demo.transfers.values(), *demo.accounts.values()]:
        if found.level == HIGH:
            assert re.search(r"\d", found.reasons[0])


def test_chains_of_intermediaries_are_found(demo):
    routes = {" → ".join([scheme.transfers[0].sender, *(item.receiver for item in scheme.transfers)])
              for scheme in demo.schemes if scheme.kind == CHAIN}
    assert routes == {
        "ACC0214 → ACC0127 → ACC0108 → ACC0216 → ACC0060",
        "ACC0207 → ACC0200 → ACC0052 → ACC0192 → ACC0055",
        "ACC0054 → ACC0141 → ACC0023 → ACC0150 → ACC0197 → ACC0177",
        "ACC0158 → ACC0148 → ACC0162 → ACC0218 → ACC0012 → ACC0093",
        "ACC0076 → ACC0193 → ACC0073 → ACC0229 → ACC0164",
    }


@pytest.mark.parametrize(("kind", "found"), [(RING, 2), (SPLIT_MERGE, 1), (TWO_CITIES, 4)])
def test_own_features_find_operations(demo, kind, found):
    assert kind in OWN_IDEAS
    schemes = [scheme for scheme in demo.schemes if scheme.kind == kind]
    assert len(schemes) == found
    assert all(demo.riskiest(scheme).score >= LEVEL_HIGH for scheme in schemes)


def test_honest_accounts_are_recognised(demo):
    assert {account: demo.roles[account] for account in HONEST} == HONEST
    shops = [account for account, role in demo.roles.items() if role == roles.MERCHANT]
    assert len(shops) == 14
    assert all(demo.accounts[account].score < 40 for account in [*HONEST, *shops])


def test_reasons_match_the_data(demo):
    """Пересчитываем причину «в N раз выше обычной» по самим операциям."""
    item = demo.ledger.by_id["T000433"]
    usual = demo.features.usual(item)
    outgoing = sorted(other.amount for other in demo.ledger.outgoing[item.sender] if other.id != item.id)
    assert usual.is_own
    assert outgoing[0] <= usual.amount <= outgoing[-1]
    assert f"{item.amount / usual.amount:.0f}" in demo.features.versus_usual(item)


def test_same_file_gives_same_scores_in_any_row_order(demo):
    table = load_transactions(DEMO).transactions
    for order in (table, table.sample(frac=1, random_state=1).reset_index(drop=True)):
        again = analyze(order)
        assert {item: found.score for item, found in again.transfers.items()} == \
               {item: found.score for item, found in demo.transfers.items()}
        assert [scheme.id for scheme in again.schemes] == [scheme.id for scheme in demo.schemes]


def test_other_names_of_accounts_do_not_change_scores(demo):
    """Оценка зависит от поведения, а не от номеров счетов."""
    table = load_transactions(DEMO).transactions
    for column in ("sender_account", "receiver_account"):
        table[column] = "Z" + table[column].str[::-1]
    again = analyze(table)
    assert {item: found.score for item, found in again.transfers.items()} == \
           {item: found.score for item, found in demo.transfers.items()}
