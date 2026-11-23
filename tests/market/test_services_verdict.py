"""Verdict, alert and bell helpers in market.services."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.utils import timezone

from market.models import CompetitorOffer, PriceAlertDismissal
from market.services import (
    alert_is_active,
    bell_count,
    dismiss_alert,
    fresh_confirmed_prices,
    listing_verdict,
)
from tests.factories import make_account, make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db


def add_offer(product, price, status="confirmed", days_ago=0, url=None, platform="noon"):
    url = url or f"https://{platform}.example/{product.pk}/{price}/{status}/{days_ago}"
    return CompetitorOffer.objects.create(
        account=product.account, product=product, url=url, domain=f"{platform}.example",
        platform=platform, status=status, latest_price=D(str(price)),
        last_seen=timezone.now() - timedelta(days=days_ago),
    )


@pytest.fixture
def setup():
    """An account with a 15% referral fee, a product costing 40 and a listing at 99."""
    account = make_account("Shop A")
    make_schedule(referral_pct=D("0.15"))
    product = make_product(account)
    make_cost(product, purchase="40")
    listing = make_listing(product, price="99", fulfilment_fee_override=D("0"))
    return account, product, listing


def test_stale_confirmed_offer_ignored(setup):
    _, product, listing = setup
    add_offer(product, 90, days_ago=15)
    assert fresh_confirmed_prices(product) == []
    assert listing_verdict(listing).kind == "nodata"


def test_pending_offers_never_count(setup):
    _, product, listing = setup
    add_offer(product, 90, status="pending")
    add_offer(product, 80, status="rejected", url="https://x.example/r")
    assert listing_verdict(listing).kind == "nodata"


def test_cheapest_across_platforms_used(setup):
    _, product, listing = setup
    add_offer(product, 95, platform="noon")
    add_offer(product, 92, platform="amazon_sa")
    add_offer(product, 97, platform="salla")
    assert fresh_confirmed_prices(product) == [D("92"), D("95"), D("97")]
    v = listing_verdict(listing)
    assert v.competitor_price == D("92")
    assert v.kind == "cheaper"  # profit at 92 is well above target
    assert v.can_set_price


def test_best_has_headroom(setup):
    _, product, listing = setup
    add_offer(product, 110)
    v = listing_verdict(listing)
    assert v.kind == "best"
    assert v.headroom_price == D("109")
    assert v.headroom_gain > 0


def test_dismissal_hides_until_cheaper(setup):
    _, product, listing = setup
    add_offer(product, 98)  # a competitor cheaper than our 99
    v = listing_verdict(listing)
    assert alert_is_active(listing, v)
    dismiss_alert(listing, v)
    assert not alert_is_active(listing, listing_verdict(listing))
    add_offer(product, 95, url="https://other.example/95")
    v = listing_verdict(listing)
    assert v.competitor_price == D("95")
    assert alert_is_active(listing, v)
    assert PriceAlertDismissal.objects.for_account(listing.account).count() == 1


def test_alert_not_active_when_best(setup):
    _, product, listing = setup
    add_offer(product, 120)
    assert not alert_is_active(listing, listing_verdict(listing))


def test_bell_counts_pending_and_alerts(setup):
    account, product, listing = setup
    assert bell_count(account) == 0
    add_offer(product, 90, status="pending")
    assert bell_count(account) == 1
    add_offer(product, 95, url="https://c.example/1")  # confirmed and cheaper: an alert
    assert bell_count(account) == 2
    dismiss_alert(listing, listing_verdict(listing))
    assert bell_count(account) == 1


def test_bell_ignores_stale_offers_and_other_accounts(setup):
    account, product, listing = setup
    add_offer(product, 90, days_ago=20)
    other = make_account("Shop B")
    other_product = make_product(other, sku="B-1")
    make_listing(other_product, price="99")
    add_offer(other_product, 50)
    add_offer(other_product, 40, status="pending", url="https://b.example/p")
    assert bell_count(account) == 0
    assert bell_count(other) == 2


def test_bell_query_count_does_not_grow_with_listings(setup, django_assert_max_num_queries):
    account, product, _ = setup
    add_offer(product, 90)

    def count_queries():
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            bell_count(account)
        return len(ctx)

    few = count_queries()
    for i in range(5):
        p = make_product(account, sku=f"MORE-{i}")
        make_listing(p, price="99")
        add_offer(p, 80, url=f"https://m.example/{i}")
    assert count_queries() == few
    with django_assert_max_num_queries(few):
        assert bell_count(account) == 6


def test_best_with_incomplete_fees_at_listing_price_has_no_headroom():
    account = make_account("Shop C")
    make_schedule(referral_pct=D("0.15"), complete=False)  # fees only partly known
    product = make_product(account)
    make_cost(product, purchase="40")
    listing = make_listing(product, price="99")
    add_offer(product, 120)
    v = listing_verdict(listing)
    assert v.kind == "best"
    assert v.upper_bound
    assert v.headroom_price is None


def test_dismiss_alert_on_nodata_writes_nothing(setup):
    account, _, listing = setup
    dismiss_alert(listing, listing_verdict(listing))
    assert PriceAlertDismissal.objects.for_account(account).count() == 0


def test_verdicts_for_rows_matches_listing_verdict(setup):
    from market.services import verdicts_for_rows

    account, product, listing = setup
    add_offer(product, 90)  # cheaper than the listing at 99
    other = make_listing(make_product(account, sku="NODATA"), price="50")
    result = verdicts_for_rows(account, [listing, other])
    assert result[listing.pk] == listing_verdict(listing)
    assert result[other.pk].kind == "nodata"


def test_verdicts_for_rows_query_count(setup):
    """The account's offers are loaded in ONE query, however many listings there are."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from market.services import verdicts_for_rows

    account, product, listing = setup

    def offer_queries(listings):
        with CaptureQueriesContext(connection) as ctx:
            verdicts_for_rows(account, listings)
        return sum("market_competitoroffer" in q["sql"] for q in ctx.captured_queries)

    few = [listing, make_listing(make_product(account, sku="P2"), price="50")]
    many = few + [make_listing(make_product(account, sku=f"M{n}"), price="60") for n in range(4)]
    assert offer_queries(few) == 1
    assert offer_queries(many) == 1
