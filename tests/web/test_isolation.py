"""Tenant isolation for the product, cost, listing and fee-override pages.

Invariant #1: a seller can never see or change another seller's data. Every URL that
takes an id must answer 404 (not 403, so the id's existence is not revealed) when the
id belongs to another account, for GET and for POST. Anonymous visitors go to login.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from catalog.models import AccountFeeOverride, Listing, Product, ProductCost
from market.models import CompetitorOffer
from tests.factories import channel, make_cost, make_listing, make_product

pytestmark = pytest.mark.django_db

# (url name, which of the other account's objects supplies the pk)
URLS_WITH_PK = [
    ("product_detail", "product"),
    ("product_edit", "product"),
    ("product_delete", "product"),
    ("cost_create", "product"),
    ("listing_create", "product"),
    ("listing_edit", "listing"),
    ("listing_delete", "listing"),
    ("listing_target", "listing"),
    ("override_delete", "override"),
    ("market_check", "product"),
    ("offer_confirm", "offer"),
    ("offer_reject", "offer"),
    ("market_set_price", "listing"),
    ("market_dismiss", "listing"),
]


def make_offer_for(product):
    """A pending competitor offer owned by the product's account."""
    return CompetitorOffer.objects.create(
        account=product.account, product=product, url="https://noon.com/x", domain="noon.com",
        platform="noon", latest_price=Decimal("90"), last_seen=timezone.now())


@pytest.fixture
def setup(client, two_accounts):
    """Log in as seller A; seller B owns a product with a cost and a listing."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    other_product = make_product(account_b, sku="B-1", name_en="B's kettle")
    make_cost(other_product, purchase="10")
    other_listing = make_listing(other_product, "noon", price="50")
    other_override = AccountFeeOverride.objects.create(
        account=account_b, channel=channel("salla"), payment_pct=Decimal("0.02"))
    other_offer = make_offer_for(other_product)
    return {"account_a": account_a, "product": other_product, "listing": other_listing,
            "override": other_override, "offer": other_offer}


# A POST body that would be valid for each form, so a 404 can only come from the lookup.
VALID_POST = {
    "name_en": "Hijacked", "sku": "HACK", "purchase": "1", "currency": "SAR",
    "effective_from": "2026-01-01", "channel": "", "price": "1", "own_shipping": "0",
    "kind": "margin_pct", "value": "20",
}


def expected_status(name, method):
    """404 everywhere, except the wrong method on a one-method page.

    The product page only answers GET; the target calculator and the market check,
    confirm and reject actions only answer POST, so the other
    method gets 405 Method Not Allowed for EVERY id (own, foreign or missing; see
    test_detail_post_is_405_for_own_product_too), which reveals nothing about whether
    another seller's id exists.
    """
    wrong_method = {("product_detail", "post"), ("listing_target", "get"),
                    ("market_check", "get"), ("offer_confirm", "get"),
                    ("offer_reject", "get"), ("market_set_price", "get"),
                    ("market_dismiss", "get")}
    return 405 if (name, method) in wrong_method else 404


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(("name", "kind"), URLS_WITH_PK)
def test_isolation_404s(client, setup, method, name, kind):
    url = reverse(name, args=[setup[kind].pk])
    response = getattr(client, method)(url, VALID_POST if method == "post" else None)
    assert response.status_code == expected_status(name, method)


def test_detail_post_is_405_for_own_product_too(client, setup):
    own = make_product(setup["account_a"], sku="A-1")
    assert client.post(reverse("product_detail", args=[own.pk])).status_code == 405


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(("name", "kind"), URLS_WITH_PK)
def test_isolation_404s_for_htmx_too(client, setup, method, name, kind):
    """HTMX requests take the same lookups; an HX-Request header changes nothing."""
    url = reverse(name, args=[setup[kind].pk])
    response = getattr(client, method)(
        url, VALID_POST if method == "post" else None, HTTP_HX_REQUEST="true"
    )
    assert response.status_code == expected_status(name, method)


def test_isolation_posts_change_nothing(client, setup):
    """After every refused POST, B's rows are exactly as they were."""
    product, listing = setup["product"], setup["listing"]
    for name, kind in URLS_WITH_PK:
        client.post(reverse(name, args=[setup[kind].pk]), VALID_POST)
    product.refresh_from_db()
    listing.refresh_from_db()
    assert product.name_en == "B's kettle"
    assert ProductCost.objects.for_account(product.account).count() == 1
    assert Listing.objects.for_account(product.account).count() == 1
    assert AccountFeeOverride.objects.for_account(product.account).count() == 1
    assert Product.objects.for_account(setup["account_a"]).count() == 0
    assert CompetitorOffer.objects.unscoped().get(pk=setup["offer"].pk).status == "pending"


ALL_URLS = [("product_list", None), ("product_create", None), ("settings", None),
            ("override_create", None), *URLS_WITH_PK]


@pytest.mark.parametrize(("name", "kind"), ALL_URLS)
def test_anonymous_redirected_to_login(client, two_accounts, name, kind):
    product = make_product(two_accounts[0])
    listing = make_listing(product)
    override = AccountFeeOverride.objects.create(
        account=two_accounts[0], channel=channel("salla"), payment_pct=Decimal("0.02"))
    objects = {"product": product, "listing": listing, "override": override,
               "offer": make_offer_for(product)}
    url = reverse(name, args=[objects[kind].pk] if kind else [])
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith(reverse("account_login"))
