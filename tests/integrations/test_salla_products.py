"""Task 7: read-only Salla product sync and the cost-suggestion flow.

Salla is never called for real: an httpx.MockTransport serves the fixtures.
"""

import inspect
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from django.urls import reverse
from django.utils import timezone

from catalog.models import Listing, Product, ProductCost
from integrations.http import client
from integrations.models import StoreConnection
from integrations.salla import oauth
from integrations.salla.client import SallaClient
from integrations.salla.sync import sync_products
from tests.factories import make_account, make_cost, make_product, make_user

FIXTURES = Path(__file__).parent / "fixtures" / "salla"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def salla_settings(settings):
    settings.SALLA_CLIENT_ID = "client-1"
    settings.SALLA_CLIENT_SECRET = "secret-1"
    settings.SALLA_REDIRECT_URI = "https://hamish.example/en/integrations/salla/callback/"


class FakeSalla:
    """Serves the product pages; `script` can queue special answers for the first calls."""

    def __init__(self, pages=("products_page1.json", "products_page2.json")):
        self.pages = pages
        self.script = []        # status codes (or ("429", retry_after)) used before real answers
        self.requests = []
        self.token_posts = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            self.token_posts += 1
            return httpx.Response(200, json=fixture_token())
        self.requests.append(request)
        if self.script:
            step = self.script.pop(0)
            if step == 401:
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(429, headers={"Retry-After": str(step)},
                                  json=fixture("rate_limited.json"))
        if request.url.path == "/admin/v2/products":
            page = int(request.url.params.get("page", "1"))
            return httpx.Response(200, json=fixture(self.pages[page - 1]))
        if request.url.path.startswith("/admin/v2/products/"):
            return httpx.Response(200, json=fixture("product_detail.json"))
        return httpx.Response(404)

    def http(self):
        return client(httpx.MockTransport(self.handler))


def fixture_token():
    return fixture("token.json")


@pytest.fixture
def fake(monkeypatch):
    fake = FakeSalla()
    # The refresh call inside oauth.py builds its own client; point it at the same mock.
    monkeypatch.setattr(oauth, "allowlisted_client", fake.http)
    return fake


@pytest.fixture
def account(db):
    return make_account("Shop A", user=make_user("owner@example.com"))


def make_connection(account, **fields):
    values = dict(
        account=account, provider="salla", merchant_id="1234567", store_name="Demo Store",
        access_token="old-access", refresh_token="old-refresh",
        expires_at=timezone.now() + timedelta(days=10),
    )
    values.update(fields)
    return StoreConnection.objects.unscoped().create(**values)


def run_sync(connection, fake, **kwargs):
    return sync_products(connection, http=fake.http(), **kwargs)


def products_of(account):
    return Product.objects.for_account(account)


# --- Mapping -----------------------------------------------------------------------------


def test_sync_creates_products_and_salla_listings(account, fake):
    connection = make_connection(account)
    result = run_sync(connection, fake)
    assert (result.created, result.updated, result.skipped) == (3, 0, 0)

    kettle = products_of(account).get(external_id="1001")
    assert kettle.source == "salla"
    assert (kettle.name_ar, kettle.sku) == ("غلاية كهربائية", "KET-1")
    assert kettle.barcode == "6281000000011"
    assert kettle.weight_g == 1500
    mug = products_of(account).get(external_id="1002")
    assert (mug.name_en, mug.barcode, mug.weight_g) == ("Travel Mug", "MPN-77", 400)
    listing = Listing.objects.for_account(account).get(product=kettle)
    assert listing.channel.code == "salla"
    assert listing.price == Decimal("115.00")
    connection.refresh_from_db()
    assert connection.last_sync_at is not None


def test_sync_is_idempotent(account, fake):
    connection = make_connection(account)
    run_sync(connection, fake)
    fake.script.clear()
    result = run_sync(connection, fake)
    assert (result.created, result.updated) == (0, 3)
    assert products_of(account).count() == 3
    assert Listing.objects.for_account(account).count() == 3


def test_sync_follows_pagination(account, fake):
    run_sync(make_connection(account), fake)
    pages = [r.url.params.get("page") for r in fake.requests if r.url.path.endswith("/products")]
    assert pages == ["1", "2"]
    assert products_of(account).filter(external_id="1003").exists()


def test_sale_price_used_when_lower(account, fake):
    run_sync(make_connection(account), fake)
    prices = {
        listing.product.external_id: listing.price
        for listing in Listing.objects.for_account(account).select_related("product")
    }
    assert prices["1002"] == Decimal("69.00")    # sale 69 < price 80
    assert prices["1003"] == Decimal("100.00")   # sale 120 is higher: ignored


def test_prices_ex_vat_store_converted(account, fake):
    run_sync(make_connection(account, prices_include_vat=False), fake)
    listing = Listing.objects.for_account(account).get(product__external_id="1001")
    assert listing.price == Decimal("132.25")    # 115 x 1.15


# --- Cost suggestion ---------------------------------------------------------------------


def test_cost_price_becomes_suggestion_not_cost(account, fake):
    run_sync(make_connection(account), fake)
    kettle = products_of(account).get(external_id="1001")
    assert kettle.suggested_cost == Decimal("60.00")
    assert kettle.suggested_cost_currency == "SAR"
    assert not ProductCost.objects.for_account(account).exists()
    assert products_of(account).get(external_id="1002").suggested_cost is None


def test_confirm_suggested_creates_cost(account, fake, client):
    run_sync(make_connection(account), fake)
    kettle = products_of(account).get(external_id="1001")
    client.force_login(account.memberships.get().user)

    page = client.get(reverse("product_detail", args=[kettle.pk])).content.decode()
    assert "Salla says this costs" in page

    response = client.post(reverse("cost_confirm_suggested", args=[kettle.pk]))
    assert response.status_code == 302
    cost = ProductCost.objects.for_account(account).get(product=kettle)
    assert (cost.purchase, cost.currency, cost.effective_from) == (
        Decimal("60.00"), "SAR", timezone.localdate())
    kettle.refresh_from_db()
    assert kettle.suggested_cost is None
    # Syncing again does not bring the banner back for a number already in use.
    fake.script.clear()
    run_sync(StoreConnection.objects.unscoped().get(account=account), fake)
    kettle.refresh_from_db()
    assert kettle.suggested_cost is None


def test_confirm_suggested_is_owner_scoped(account, fake, client):
    run_sync(make_connection(account), fake)
    kettle = products_of(account).get(external_id="1001")
    other = make_account("Shop B", user=make_user("other@example.com"))
    client.force_login(other.memberships.get().user)
    assert client.post(reverse("cost_confirm_suggested", args=[kettle.pk])).status_code == 404
    assert not ProductCost.objects.for_account(account).exists()


def test_resync_keeps_seller_edits(account, fake):
    connection = make_connection(account)
    run_sync(connection, fake)
    kettle = products_of(account).get(external_id="1001")
    kettle.category_code = "kitchen"
    kettle.ad_cost_per_unit = Decimal("3.00")
    kettle.return_rate_pct = Decimal("4.00")
    kettle.cost_per_return = Decimal("9.00")
    kettle.longest_cm = Decimal("30.0")
    kettle.weight_g = 1800
    kettle.save()
    fake.script.clear()
    run_sync(connection, fake)
    kettle.refresh_from_db()
    assert kettle.category_code == "kitchen"
    assert kettle.ad_cost_per_unit == Decimal("3.00")
    assert kettle.return_rate_pct == Decimal("4.00")
    assert kettle.cost_per_return == Decimal("9.00")
    assert kettle.longest_cm == Decimal("30.0")
    assert kettle.weight_g == 1800


def test_sku_clash_with_manual_product_links_instead_of_duplicating(account, fake):
    manual = make_product(account, sku="KET-1", name_en="My kettle", category_code="kitchen")
    make_cost(manual, purchase="50")
    result = run_sync(make_connection(account), fake)
    assert (result.created, result.updated) == (2, 1)
    assert products_of(account).filter(sku="KET-1").count() == 1
    manual.refresh_from_db()
    assert (manual.source, manual.external_id) == ("salla", "1001")
    assert manual.category_code == "kitchen"
    assert manual.name_en == "My kettle"          # the English name the seller typed stays
    assert ProductCost.objects.for_account(account).filter(product=manual).count() == 1


# --- Client behaviour --------------------------------------------------------------------


def test_rate_limit_retry_after(account, fake):
    sleeps = []
    fake.script = [7]
    salla = SallaClient(make_connection(account), http=fake.http(), sleeper=sleeps.append)
    items, next_page = salla.list_products(1)
    assert sleeps == [7.0]
    assert len(items) == 2 and next_page == 2


def test_rate_limit_wait_is_capped_and_retries_are_limited(account, fake):
    sleeps = []
    fake.script = [500, 500, 500, 500]   # 4 x 429: the 4th is not retried
    salla = SallaClient(make_connection(account), http=fake.http(), sleeper=sleeps.append)
    with pytest.raises(Exception, match="429"):
        salla.list_products(1)
    assert sleeps == [60.0, 60.0, 60.0]


def test_401_refreshes_once(account, fake):
    fake.script = [401]
    connection = make_connection(account)
    salla = SallaClient(connection, http=fake.http(), sleeper=lambda s: None)
    items, _next = salla.list_products(1)
    assert len(items) == 2
    assert fake.token_posts == 1
    assert len(fake.requests) == 2
    assert fake.requests[1].headers["Authorization"] == "Bearer new-access-token"


def test_401_twice_gives_up(account, fake):
    fake.script = [401, 401]
    salla = SallaClient(make_connection(account), http=fake.http(), sleeper=lambda s: None)
    with pytest.raises(Exception, match="401"):
        salla.list_products(1)
    assert fake.token_posts == 1


def test_get_product_and_order_use_get_only(account, fake):
    salla = SallaClient(make_connection(account), http=fake.http())
    assert salla.get_product("1001")["id"] == 1001
    assert {r.method for r in fake.requests} == {"GET"}


def test_client_has_no_write_methods():
    public = {name for name, _fn in inspect.getmembers(SallaClient, inspect.isfunction)
              if not name.startswith("_")}
    assert public == {"list_products", "get_product", "list_orders", "get_order"}
    source = inspect.getsource(SallaClient)
    for verb in (".post(", ".put(", ".patch(", ".delete("):
        assert verb not in source
    assert date  # (date is used by list_orders' signature)
