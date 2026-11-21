"""Catalog models: seeded channels, isolation, the same-account rule, current_cost."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from catalog.models import ActualFeeSummary, Channel, Listing, Product, ProductCost
from tests.factories import channel, make_cost, make_product

pytestmark = pytest.mark.django_db

SEEDED = {"amazon_sa", "noon", "salla", "zid", "shopify", "physical", "other"}


def test_seeded_channels_exist():
    channels = list(Channel.objects.all())
    assert {c.code for c in channels} == SEEDED
    assert len(channels) == 7
    for c in channels:
        assert c.name_en and c.name_ar
        assert c.kind in {"marketplace", "own_store", "physical"}


def test_product_for_account_isolation(two_accounts):
    a, b = two_accounts
    pa = make_product(a, sku="X")
    make_product(b, sku="X")  # same SKU is fine in another account
    assert list(Product.objects.for_account(a)) == [pa]


def test_sku_unique_per_account_when_not_blank(two_accounts):
    a, _ = two_accounts
    make_product(a, sku="")
    make_product(a, sku="")  # blank SKUs never clash
    make_product(a, sku="DUP")
    with pytest.raises(IntegrityError):
        make_product(a, sku="DUP")


def test_product_needs_a_name(two_accounts):
    a, _ = two_accounts
    product = Product(account=a, sku="N", name_en="", name_ar="")
    with pytest.raises(ValidationError):
        product.full_clean()
    assert Product(account=a, sku="N", name_ar="غلاية").full_clean() is None


def test_current_cost_is_latest_effective(two_accounts):
    a, _ = two_accounts
    product = make_product(a)
    assert product.current_cost is None
    make_cost(product, purchase="10", effective_from=date(2026, 1, 1))
    newest = make_cost(product, purchase="12", effective_from=date(2026, 6, 1))
    make_cost(product, purchase="11", effective_from=date(2026, 3, 1))
    assert product.current_cost == newest


def test_cost_on_date(two_accounts):
    a, _ = two_accounts
    product = make_product(a)
    old = make_cost(product, purchase="40", effective_from=date(2026, 1, 1))
    future = make_cost(product, purchase="80", effective_from=date(2027, 6, 1))
    assert product.cost_on(date(2025, 12, 31)) is None
    assert product.cost_on(date(2026, 1, 1)) == old
    assert product.cost_on(date(2026, 11, 21)) == old
    assert product.cost_on(date(2027, 7, 1)) == future
    assert product.current_cost == future  # unchanged: newest, whatever the date


def test_cost_on_uses_prefetched_costs(two_accounts, django_assert_num_queries):
    """With prefetched costs, cost_on() gives the same answer without a query."""
    from django.db.models import Prefetch

    a, _ = two_accounts
    product = make_product(a)
    make_cost(product, purchase="40", effective_from=date(2026, 1, 1))
    same_day_newer = make_cost(product, purchase="45", effective_from=date(2026, 1, 1))
    future = make_cost(product, purchase="80", effective_from=date(2027, 6, 1))
    costs = Prefetch("costs", queryset=ProductCost.objects.for_account(a))
    (loaded,) = Product.objects.for_account(a).prefetch_related(costs)
    with django_assert_num_queries(0):
        assert loaded.cost_on(date(2025, 12, 31)) is None
        assert loaded.cost_on(date(2026, 11, 21)) == same_day_newer  # same date: newest id
        assert loaded.cost_on(date(2027, 7, 1)) == future


# --- Invariant (a): an owned row may only point at a product of the same account -------


def test_cost_for_other_accounts_product_is_rejected(two_accounts):
    a, b = two_accounts
    product_b = make_product(b)
    cost = ProductCost(account=a, product=product_b, purchase=D("1"), inbound_shipping=D("0"),
                       customs=D("0"), packaging=D("0"), other=D("0"),
                       effective_from=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        cost.full_clean()
    with pytest.raises(ValidationError):
        cost.save()
    assert not ProductCost.objects.unscoped().exists()


def test_listing_for_other_accounts_product_is_rejected(two_accounts):
    a, b = two_accounts
    listing = Listing(account=a, product=make_product(b), channel=channel(), price=D("50"))
    with pytest.raises(ValidationError):
        listing.full_clean()
    with pytest.raises(ValidationError):
        listing.save()


def test_actual_for_other_accounts_product_is_rejected(two_accounts):
    a, b = two_accounts
    summary = ActualFeeSummary(account=a, product=make_product(b), channel=channel(),
                               period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                               units=1)
    with pytest.raises(ValidationError):
        summary.full_clean()
    with pytest.raises(ValidationError):
        summary.save()
