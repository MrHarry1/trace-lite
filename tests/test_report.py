"""Отчёт аналитика в PDF собирается для любой схемы и любого счёта."""

from datetime import timedelta

import pytest
from conftest import NOON

from trace_lite.report import account_report, scheme_report


@pytest.mark.parametrize("kind", ["chain", "split_merge", "ring", "fan_in", "structuring", "night_burst", "two_cities",
                                  "amount", "collection"])
def test_scheme_report(demo, kind):
    scheme = next(scheme for scheme in demo.schemes if scheme.kind == kind)
    content = scheme_report(demo, scheme)
    assert content.startswith(b"%PDF")
    assert content.count(b"/Type /Page\n") <= 2


@pytest.mark.parametrize("account", ["ACC0214", "ACC0127", "ACC0126", "ACC0094", "ACC0001"])
def test_account_report(demo, account):
    assert account_report(demo, account).startswith(b"%PDF")


def test_report_survives_any_account_name(book):
    """Угловая скобка в номере не ломает разметку, длинный номер переносится на новую строку."""
    names = ["A<B&C", "KZ00 0000 0000 0000 0000 0001", "KZ000000000000000000000002", "D\"E"]
    for step, (sender, receiver) in enumerate(zip(names, names[1:], strict=False)):
        book.pay(NOON + timedelta(minutes=20 * step), sender, receiver, 90_000 - 1_000 * step)
    analysis = book.analyze()
    assert scheme_report(analysis, analysis.schemes[0]).startswith(b"%PDF")
    assert all(account_report(analysis, name).startswith(b"%PDF") for name in names)
