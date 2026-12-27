"""Отчёт аналитика в PDF собирается для любой схемы и любого счёта."""

import pytest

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
