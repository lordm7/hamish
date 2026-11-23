"""The weekly market summary email."""

from decimal import Decimal as D

import pytest
from django.core import mail
from django.core.mail import send_mail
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

    assert sent == (1, 0)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["wanted@example.com"]


def test_each_account_gets_its_own_numbers():
    make_schedule(referral_pct=D("0.15"))
    one = active_account("One")
    add_offer(product_with_listing(one, "A"), 90, status="pending")
    two = active_account("Two")
    for sku in ("B", "C", "D"):
        add_offer(product_with_listing(two, sku), 90, status="pending")

    send_weekly_summaries(today())

    bodies = {message.to[0]: message.body for message in mail.outbox}
    assert "بانتظار تأكيدك: 1" in bodies["one@example.com"]
    assert "بانتظار تأكيدك: 3" in bodies["two@example.com"]


def test_one_failed_email_does_not_stop_the_others(monkeypatch):
    make_schedule(referral_pct=D("0.15"))
    with_news(active_account("Broken"))
    with_news(active_account("Fine"))

    def flaky(subject, body, sender, recipients):
        if recipients == ["broken@example.com"]:
            raise OSError("smtp down")
        return send_mail(subject, body, sender, recipients)

    monkeypatch.setattr("market.emails.send_mail", flaky)

    assert send_weekly_summaries(today()) == (1, 1)
    assert [message.to for message in mail.outbox] == [["fine@example.com"]]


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
    # An absolute link: the email is read outside the site.
    assert "https://hamish.example/ar/market/" in message.body
    assert "Hello" not in message.body  # no English left over
