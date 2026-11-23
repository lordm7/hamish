"""The weekly market summary email."""

from decimal import Decimal as D

import pytest
from django.core import mail
from django.utils import timezone

from market.emails import send_weekly_summaries, weekly_summary
from tests.factories import make_cost, make_listing, make_product, make_schedule
from tests.market.test_selection import active_account
from tests.market.test_services_verdict import add_offer

pytestmark = pytest.mark.django_db


def today():
    return timezone.localdate()


def product_with_listing(account, sku, cost="40", price="99"):
    product = make_product(account, sku=sku, name_en=sku)
    make_cost(product, purchase=cost)
    make_listing(product, price=price, fulfilment_fee_override=D("0"))
    return product


def with_news(account):
    """An account with one offer waiting for confirmation (enough for an email)."""
    product = product_with_listing(account, "NEWS")
    add_offer(product, 90, status="pending")
    return account


def test_summary_counts():
    make_schedule(referral_pct=D("0.15"))
    account = active_account("Shop A")
    add_offer(product_with_listing(account, "BEST"), 200)  # we are cheaper: best
    add_offer(product_with_listing(account, "LOSE"), 30)  # 30 is below the cost: losing
    add_offer(product_with_listing(account, "NONE"), 90, status="pending")  # nodata

    summary = weekly_summary(account, today())

    assert summary == {
        "best": 1, "cheaper": 0, "squeezed": 0, "losing": 1, "nodata": 1,
        "alerts": 1, "pending": 1,
    }


def test_sends_only_to_opted_in_verified_with_news():
    make_schedule(referral_pct=D("0.15"))
    with_news(active_account("Wanted"))
    active_account("Quiet")  # nothing new to tell
    opted_out = with_news(active_account("Opted Out"))
    opted_out.market_email = False
    opted_out.save(update_fields=["market_email"])
    with_news(active_account("Demo", is_demo=True))
    with_news(active_account("Unverified", verified=False))

    sent = send_weekly_summaries(today())

    assert sent == 1
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["wanted@example.com"]


def test_email_is_arabic(settings):
    settings.SITE_URL = "https://hamish.example"
    make_schedule(referral_pct=D("0.15"))
    account = with_news(active_account("Wanted"))
    account.name = "Tom & Sons"
    account.save(update_fields=["name"])

    send_weekly_summaries(today())

    message = mail.outbox[0]
    assert "Tom & Sons" in message.body  # plain text: no HTML escaping
    assert "فحص السوق" in message.subject
    assert "\n" not in message.subject
    assert "بانتظار تأكيدك" in message.body  # "waiting for your confirmation"
    assert "https://hamish.example/ar/market/" in message.body
    assert "Hello" not in message.body  # no English left over
