"""The Market page (products needing attention) and the notification bell in the nav."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from market.models import CompetitorOffer
from tests.factories import make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db


@pytest.fixture
def seller(client, two_accounts):
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def make_offer(product, price="99", status="pending", url="https://noon.com/x"):
    return CompetitorOffer.objects.create(
        account=product.account, product=product, url=url, domain="noon.com",
        platform="noon", store_name="TechZone", title="Kettle", status=status,
        latest_price=Decimal(price), last_seen=timezone.now() - timedelta(days=0),
    )


def test_market_page_lists_only_attention_products(seller):
    client, account, _ = seller
    make_schedule("amazon_sa")
    waiting = make_product(account, sku="W-1", name_en="Waiting Kettle")
    make_offer(waiting, status="pending")
    alerted = make_product(account, sku="A-1", name_en="Alerted Toaster")
    make_cost(alerted, purchase="40")
    make_listing(alerted, "amazon_sa", price="120")
    make_offer(alerted, price="99", status="confirmed", url="https://noon.com/a")
    quiet = make_product(account, sku="Q-1", name_en="Quiet Blender")
    make_cost(quiet, purchase="40")
    make_listing(quiet, "amazon_sa", price="90")
    make_offer(quiet, price="99", status="confirmed", url="https://noon.com/q")  # we are cheaper

    response = client.get(reverse("market"))
    assert response.status_code == 200
    html = response.content.decode()
    assert f'id="market-{waiting.pk}"' in html
    assert f'id="market-{alerted.pk}"' in html
    assert f'id="market-{quiet.pk}"' not in html
    assert "Searches left today" in html
    assert "Nothing needs your attention" not in html


def test_market_page_empty_state(seller):
    client, _, _ = seller
    html = client.get(reverse("market")).content.decode()
    assert "Nothing needs your attention. Hamish checks your products every week." in html


def test_market_page_other_account_invisible(seller):
    client, _, account_b = seller
    theirs = make_product(account_b, sku="B-1", name_en="Their Kettle")
    make_offer(theirs, status="pending")
    html = client.get(reverse("market")).content.decode()
    assert f'id="market-{theirs.pk}"' not in html
    assert "Their Kettle" not in html


def test_market_page_requires_login(client):
    assert client.get(reverse("market")).status_code == 302


def test_bell_count_in_nav(seller):
    client, account, _ = seller
    make_schedule("amazon_sa")
    product = make_product(account, sku="B-1")
    make_offer(product, status="pending", url="https://noon.com/1")
    make_offer(product, status="pending", url="https://noon.com/2")
    other = make_product(account, sku="B-2", name_en="Toaster")
    make_cost(other, purchase="40")
    make_listing(other, "amazon_sa", price="120")
    make_offer(other, price="99", status="confirmed", url="https://noon.com/3")

    html = client.get(reverse("dashboard")).content.decode()
    assert "Market check: 3 items need attention" in html
    assert reverse("market") in html


def test_bell_absent_when_logged_out(client):
    html = client.get(reverse("calculator")).content.decode()
    assert "need attention" not in html
    assert 'href="' + reverse("market") + '"' not in html
