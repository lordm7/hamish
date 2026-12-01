"""Walkthrough fixes (2026-12-01): pages must never promise or show more than we know.

1. The Market page does not promise searches or weekly checks when market check is off.
2. A self-ship listing without a shipping cost shows its profit as "at most", with a
   link to the listing form where the cost goes; an empty field stays "not entered".
3. No category chosen (Amazon.sa/noon): the card says the default rate is used.
4. The Salla tab without a Salla app points to the file import instead of a dead end.
"""

from decimal import Decimal

import pytest
from django.urls import reverse

from catalog.models import Listing
from tests.factories import channel, make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db


@pytest.fixture
def seller(client, two_accounts):
    account, _ = two_accounts
    client.force_login(account.memberships.get().user)
    return client, account


# --- 1. Market page -------------------------------------------------------------------


def test_market_page_without_a_provider_promises_nothing(seller, settings):
    client, _ = seller
    settings.MARKET_FAKE_FOR_REAL_ACCOUNTS = False  # production without a search key
    html = client.get("/en/market/").content.decode()
    assert "Searches left today" not in html
    assert "checks your products every week" not in html
    assert "switched on yet. When it is, Hamish will compare your prices" in html


def test_market_page_with_a_provider_keeps_the_counter(seller):
    client, _ = seller  # tests use the fake provider for real accounts
    html = client.get("/en/market/").content.decode()
    assert "Searches left today" in html
    assert "checks your products every week" in html


# --- 2. Shipping not entered ------------------------------------------------------------


def test_self_ship_card_without_shipping_is_at_most_with_a_link(seller):
    client, account = seller
    make_schedule("amazon_sa", referral_pct=Decimal("0.10"))
    product = make_product(account)
    make_cost(product, purchase="20")
    listing = make_listing(product, "amazon_sa", price="99", own_shipping=None)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "Unknown: add your shipping cost on the listing" in html
    assert reverse("listing_edit", args=[listing.pk]) in html
    assert "before your shipping cost" in html  # the "at most" note
    assert "Cost missing" in html  # the badge: never a green "Profitable"
    assert ">Profitable<" not in html


def test_empty_shipping_field_is_saved_as_not_entered(seller):
    client, account = seller
    product = make_product(account)
    data = {"channel": str(channel("noon").pk), "price": "99.00", "fulfilment_method": "",
            "category_code": "", "fulfilment_fee_override": "", "own_shipping": ""}
    client.post(reverse("listing_create", args=[product.pk]), data)
    assert Listing.objects.for_account(account).get(product=product).own_shipping is None


def test_zero_shipping_field_is_saved_as_zero(seller):
    client, account = seller
    product = make_product(account)
    data = {"channel": str(channel("noon").pk), "price": "99.00", "fulfilment_method": "",
            "category_code": "", "fulfilment_fee_override": "", "own_shipping": "0"}
    client.post(reverse("listing_create", args=[product.pk]), data)
    assert Listing.objects.for_account(account).get(product=product).own_shipping == 0


# --- 3. No category chosen ---------------------------------------------------------------


def test_card_says_when_no_category_was_chosen(seller):
    client, account = seller
    make_schedule("amazon_sa", referral_pct=Decimal("0.10"))
    make_schedule("amazon_sa", category_code="beauty", referral_pct=Decimal("0.08"))
    product = make_product(account)
    make_cost(product, purchase="20")
    make_listing(product, "amazon_sa", price="99")
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "No category chosen, so the channel&#x27;s default fee rate is used." in html


# --- 4. Salla tab without a Salla app ---------------------------------------------------


def test_salla_tab_without_an_app_points_to_the_import(seller, settings):
    client, _ = seller
    settings.SALLA_CLIENT_ID = ""
    html = client.get(reverse("settings")).content.decode()
    assert "not set up on this server" not in html
    assert reverse("product_import") in html
    assert "Import products from a file" in html
