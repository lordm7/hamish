"""The run_market_checks management command (the daily job)."""

from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from ai.offers import FoundOffer, SearchResult
from market.models import CompetitorOffer, MarketCheck
from tests.market.test_selection import active_account, listed_product

pytestmark = pytest.mark.django_db


class StubProvider:
    """Counts its searches; can use the shared budget and fail on chosen calls."""

    name = "stub"

    def __init__(self, uses_budget=False, fail_on=()):
        self.uses_budget = uses_budget
        self.fail_on = set(fail_on)  # call numbers (1-based) that raise
        self.calls = 0

    def search(self, query):
        self.calls += 1
        if self.calls in self.fail_on:
            raise RuntimeError("provider blew up")
        offer = FoundOffer(url=f"https://noon.com/p/{query.name_en}", title=query.name_en,
                           store_name="Noon", price=Decimal("50"))
        return SearchResult(offers=(offer,), dropped=0, provider="stub", model="stub-1")


def use_provider(monkeypatch, provider):
    """run_check asks market.services.provider_for for the provider: hand it ours."""
    monkeypatch.setattr("market.services.provider_for", lambda account: provider)


def run(*args):
    out = StringIO()
    call_command("run_market_checks", *args, stdout=out)
    return out.getvalue()


def three_due_products():
    account = active_account("Shop A")
    return [listed_product(account, f"P{i}") for i in (1, 2, 3)]


def test_command_runs_queue_and_reports(settings):
    settings.MARKET_PROVIDER = "fake"  # the real fake provider: no network
    products = three_due_products()
    output = run()
    assert "Checked 3 product(s), 0 failed, 0 skipped (budget)." in output
    for product in products:
        check = MarketCheck.objects.for_account(product.account).get(product=product)
        assert (check.trigger, check.status) == ("weekly", "done")
    assert CompetitorOffer.objects.for_account(products[0].account).count() == 9


def test_command_stops_on_budget(monkeypatch, settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 1
    three_due_products()
    stub = StubProvider(uses_budget=True)
    use_provider(monkeypatch, stub)
    output = run("--limit", "3")
    # The first check spends the only search; the second is skipped and the loop stops.
    assert "Checked 1 product(s), 0 failed, 1 skipped (budget)." in output
    assert stub.calls == 1
    assert MarketCheck.objects.unscoped().count() == 2  # the third was never tried


def test_limit_defaults_to_the_remaining_budget(monkeypatch, settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 2
    three_due_products()
    stub = StubProvider(uses_budget=True)
    use_provider(monkeypatch, stub)
    assert "Checked 2 product(s), 0 failed, 0 skipped (budget)." in run()


def test_one_failure_does_not_stop(monkeypatch):
    three_due_products()
    stub = StubProvider(fail_on={1})
    use_provider(monkeypatch, stub)
    output = run("--limit", "3")
    assert "Checked 2 product(s), 1 failed, 0 skipped (budget)." in output
    assert stub.calls == 3


def test_account_option(monkeypatch):
    three_due_products()
    other = listed_product(active_account("Shop B"), "B1")
    stub = StubProvider()
    use_provider(monkeypatch, stub)
    output = run("--limit", "10", "--account", str(other.account_id))
    assert "Checked 1 product(s), 0 failed, 0 skipped (budget)." in output


def test_summaries_option_sends_emails(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "market.management.commands.run_market_checks.send_weekly_summaries",
        lambda today: sent.append(today) or 4,
    )
    output = run("--summaries", "--limit", "0")
    assert "Checked 0 product(s), 0 failed, 0 skipped (budget)." in output
    assert "Sent 4 weekly summary email(s)." in output
    assert len(sent) == 1
