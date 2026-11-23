"""market.selection.weekly_queue: which products the weekly job checks, in what order."""

from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from django.utils import timezone

from market.models import MarketCheck
from market.selection import weekly_queue
from tests.factories import make_account, make_listing, make_product, make_user

pytestmark = pytest.mark.django_db


def active_account(name, verified=True, last_login_days=1, is_demo=False):
    """An account whose owner has (or has not) a verified email and a recent login."""
    email = f"{name.lower().replace(' ', '-')}@example.com"
    user = make_user(email)
    user.last_login = timezone.now() - timedelta(days=last_login_days)
    user.save(update_fields=["last_login"])
    EmailAddress.objects.create(user=user, email=email, verified=verified, primary=True)
    account = make_account(name, user=user)
    account.is_demo = is_demo
    account.save(update_fields=["is_demo"])
    return account


def listed_product(account, sku, **fields):
    """A product with one listing (only listed products are checked)."""
    product = make_product(account, sku=sku, name_en=sku, **fields)
    make_listing(product)
    return product


def done_check(product, days_ago):
    return MarketCheck.objects.create(
        account=product.account, product=product, trigger="weekly", status="done",
        started_at=timezone.now() - timedelta(days=days_ago), provider="fake",
    )


def today():
    return timezone.localdate()


def test_skips_products_without_listings():
    account = active_account("Shop A")
    listed = listed_product(account, "LISTED")
    make_product(account, sku="UNLISTED", name_en="Unlisted")
    assert weekly_queue(today(), 10) == [listed]


def test_skips_demo_unverified_and_dormant_accounts():
    ok = listed_product(active_account("Active"), "OK")
    listed_product(active_account("Demo", is_demo=True), "DEMO")
    listed_product(active_account("Unverified", verified=False), "UNVERIFIED")
    listed_product(active_account("Dormant", last_login_days=61), "DORMANT")
    assert weekly_queue(today(), 10) == [ok]


def test_recently_checked_not_due():
    account = active_account("Shop A")
    recent = listed_product(account, "RECENT")
    done_check(recent, days_ago=3)
    old = listed_product(account, "OLD")
    done_check(old, days_ago=8)
    # A failed check does not count as "checked": the product stays due.
    failed = listed_product(account, "FAILED")
    MarketCheck.objects.create(
        account=account, product=failed, trigger="weekly", status="failed",
        started_at=timezone.now() - timedelta(days=1), provider="fake",
    )
    queue = weekly_queue(today(), 10)
    assert recent not in queue
    assert set(queue) == {old, failed}


def test_identifiers_first_then_oldest():
    account = active_account("Shop A")
    name_only_never = listed_product(account, "NAME-NEVER")
    branded_old = listed_product(account, "BRAND-OLD", brand="Anker")
    done_check(branded_old, days_ago=9)
    branded_older = listed_product(account, "BRAND-OLDER", barcode="6281234567890")
    done_check(branded_older, days_ago=20)
    branded_never = listed_product(account, "BRAND-NEVER", model_number="A2633")
    name_only_old = listed_product(account, "NAME-OLD")
    done_check(name_only_old, days_ago=10)

    assert weekly_queue(today(), 10) == [
        branded_never, branded_older, branded_old,  # identifiers first, oldest first
        name_only_never, name_only_old,
    ]


def test_round_robin_across_accounts():
    shop_a = active_account("Shop A")
    shop_b = active_account("Shop B")
    a1, a2, a3 = (listed_product(shop_a, f"A{i}") for i in (1, 2, 3))
    b1 = listed_product(shop_b, "B1")
    queue = weekly_queue(today(), 10)
    # One product per account in turn, so a big catalogue cannot starve a small one.
    assert queue == [a1, b1, a2, a3]


def test_limit_truncates():
    shop_a = active_account("Shop A")
    shop_b = active_account("Shop B")
    a1 = listed_product(shop_a, "A1")
    listed_product(shop_a, "A2")
    b1 = listed_product(shop_b, "B1")
    assert weekly_queue(today(), 2) == [a1, b1]
    assert weekly_queue(today(), 0) == []


def test_only_one_account():
    shop_a = active_account("Shop A")
    shop_b = active_account("Shop B")
    listed_product(shop_a, "A1")
    b1 = listed_product(shop_b, "B1")
    assert weekly_queue(today(), 10, account_id=shop_b.pk) == [b1]
