"""Task 10: real Salla sales on the profit cards, the dashboard and the settings page.

Fee table used: referral 15%, payment 0, seller NOT VAT-registered, so for a price P the
profit is 0.8275 x P - cost (VAT on fees is not reclaimable), as in test_dashboard.py.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from accounts.models import Membership
from catalog.services import listing_breakdown
from integrations.models import OrderLine
from tests.factories import channel, make_cost, make_listing, make_product, make_schedule, make_user
from tests.integrations.orders_support import make_connection

pytestmark = pytest.mark.django_db

D = Decimal


@pytest.fixture
def seller(client, two_accounts):
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    make_schedule("salla")
    make_schedule("amazon_sa")
    cache.clear()
    yield client, account_a, account_b
    cache.clear()


def sell(account, product, units, price="100", refunded=0, days_ago=5, order="o1"):
    """One synced order line (price is ex-VAT, as Salla reports it)."""
    OrderLine.objects.create(
        account=account, provider="salla", external_order_id=order, external_item_id="1",
        product=product, channel=channel("salla"),
        ordered_on=timezone.localdate() - timedelta(days=days_ago),
        status="completed", quantity=units, refunded_quantity=refunded,
        unit_price_ex_vat=D(price))


def card_page(client, product):
    return client.get(reverse("product_detail", args=[product.pk])).content.decode()


def test_real_sales_block_only_for_salla_listings_with_sales(seller):
    client, account, _other = seller
    product = make_product(account, sku="P1")
    make_cost(product, purchase="20")
    make_listing(product, channel_code="salla", price="115")
    make_listing(product, channel_code="amazon_sa", price="115")
    assert "Real sales (last 30 days)" not in card_page(client, product)  # no orders yet

    sell(account, product, units=4, price="100")
    html = card_page(client, product)
    assert html.count("Real sales (last 30 days)") == 1  # Salla card only, not Amazon's
    assert "Units sold" in html

    # Sales older than 30 days do not count.
    old = make_product(account, sku="P2")
    make_listing(old, channel_code="salla", price="115")
    sell(account, old, units=3, days_ago=45, order="o2")
    assert "Real sales (last 30 days)" not in card_page(client, old)


def test_profit_at_real_price_matches_engine(seller):
    client, account, _other = seller
    product = make_product(account, sku="P1")
    make_cost(product, purchase="20")
    listing = make_listing(product, channel_code="salla", price="200")
    sell(account, product, units=2, price="100")  # avg real price 100 x 1.15 = 115.00
    listing.price = D("115.00")
    expected = listing_breakdown(listing).profit  # 0.8275 x 115 - 20 = 75.16
    assert expected == D("75.16")
    html = card_page(client, product)
    block = html[html.index("Real sales (last 30 days)"):]
    block = block[:block.index("</p>")]
    assert "115.00" in block
    assert "75.16" in block
    assert "at most" not in block  # cost known and fees complete


def test_real_sales_profit_is_at_most_without_cost(seller):
    client, account, _other = seller
    product = make_product(account, sku="P1")  # no cost
    make_listing(product, channel_code="salla", price="200")
    sell(account, product, units=2, price="100")
    html = card_page(client, product)
    block = html[html.index("Real sales (last 30 days)"):]
    assert "at most" in block[:block.index("</p>")]


def test_actual_return_label(seller):
    client, account, _other = seller
    product = make_product(account, sku="P1", cost_per_return=D("10"))
    make_cost(product, purchase="20")
    make_listing(product, channel_code="salla", price="115")
    assert "units returned" not in card_page(client, product)  # no orders: the seller's rate

    sell(account, product, units=40, refunded=3)  # 20 or more units: the measured rate
    html = card_page(client, product)
    assert "actual (from store), " in html
    assert '>3</bdi> of <bdi class="money">40</bdi> units returned' in html


def test_dashboard_sold_column_only_when_connected(seller):
    client, account, _other = seller
    product = make_product(account, sku="P1", source="salla", external_id="1")
    make_cost(product, purchase="20")
    make_listing(product, channel_code="salla", price="115")
    sell(account, product, units=5, refunded=1)
    url = reverse("dashboard")
    html = client.get(url).content.decode()
    assert "Sold (30 days)" not in html
    assert "Salla" in html  # the product tag shows regardless

    make_connection(account)
    html = client.get(url).content.decode()
    assert "Sold (30 days)" in html
    assert '<span class="money">4</span>' in html  # 5 sold - 1 refunded
    # An htmx table swap keeps the column too.
    assert "Sold (30 days)" in client.get(url, HTTP_HX_REQUEST="true").content.decode()


def test_products_list_filters_by_source(seller):
    client, account, _other = seller
    make_product(account, sku="S1", name_en="From Salla", source="salla", external_id="1")
    make_product(account, sku="M1", name_en="By hand")
    url = reverse("product_list")
    html = client.get(url, {"source": "salla"}).content.decode()
    assert "From Salla" in html and "By hand" not in html
    html = client.get(url, {"source": "manual"}).content.decode()
    assert "By hand" in html and "From Salla" not in html
    html = client.get(url, {"source": "nonsense"}).content.decode()
    assert "From Salla" in html and "By hand" in html


def test_sync_now_owner_only_and_throttled(seller, monkeypatch):
    client, account, _other = seller
    calls = []
    monkeypatch.setattr("web.views.settings.sync_store", calls.append)
    url = reverse("sync_now")

    client.post(url)  # no connection yet: nothing runs
    assert calls == []

    make_connection(account)
    assert client.get(url).status_code == 405  # POST only
    assert client.post(url).status_code == 302
    assert len(calls) == 1
    client.post(url)  # within 5 minutes: throttled, no second sync
    assert len(calls) == 1

    # A member who is not an owner gets 403 (and no sync).
    cache.clear()
    member = make_user("member@example.com")
    Membership.objects.create(user=member, account=account, role="member")
    client.force_login(member)
    assert client.post(url).status_code == 403
    assert len(calls) == 1


def test_sync_failure_is_recorded_not_raised(seller, monkeypatch):
    client, account, _other = seller

    def boom(connection):
        raise RuntimeError("Salla down")

    monkeypatch.setattr("web.views.settings.sync_store", boom)
    connection = make_connection(account)
    assert client.post(reverse("sync_now")).status_code == 302
    connection.refresh_from_db()
    assert "Salla down" in connection.last_error


def test_other_account_sales_never_shown(seller):
    client, account, other = seller
    mine = make_product(account, sku="P1")
    make_listing(mine, channel_code="salla", price="115")
    theirs = make_product(other, sku="P1")
    sell(other, theirs, units=50, price="100", order="x1")
    assert "Real sales (last 30 days)" not in card_page(client, mine)
    make_connection(account)
    dash = client.get(reverse("dashboard")).content.decode()
    assert '<span class="money">50</span>' not in dash
