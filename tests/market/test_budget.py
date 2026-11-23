"""The global daily search budget and the per-account manual check allowance."""

from datetime import timedelta

import pytest
from django.utils import timezone

from market.budget import manual_checks_left, remaining_today, try_spend
from market.models import MarketCheck, SearchBudgetDay
from tests.factories import make_account, make_product


@pytest.fixture(autouse=True)
def _limits(settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 2
    settings.MARKET_MANUAL_PER_ACCOUNT_DAILY = 3


def test_try_spend_until_limit(db):
    assert try_spend() is True
    assert try_spend() is True
    assert try_spend() is False
    assert remaining_today() == 0


def test_new_day_resets(db):
    SearchBudgetDay.objects.create(day=timezone.localdate() - timedelta(days=1), used=2)
    assert try_spend() is True
    assert remaining_today() == 1


def _check(account, product, trigger, status, when):
    MarketCheck.objects.create(
        account=account, product=product, trigger=trigger, status=status,
        started_at=when, provider="fake",
    )


def test_manual_checks_left_counts_today_only(db):
    account = make_account("Shop")
    product = make_product(account)
    now = timezone.now()
    _check(account, product, "manual", "done", now)
    _check(account, product, "manual", "done", now)
    _check(account, product, "manual", "done", now - timedelta(days=1))
    _check(account, product, "weekly", "done", now)
    assert manual_checks_left(account) == 1
