"""Market models: account scoping, same-account guard, unique URL, privacy export."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import UnscopedQueryError
from market.models import CompetitorOffer, MarketCheck, OfferPrice, PriceAlertDismissal
from privacy.services import owned_models
from tests.factories import make_listing, make_product


def _offer(account, product, url="https://noon.com/a", **fields):
    values = dict(
        account=account, product=product, url=url, domain="noon.com", platform="noon",
        latest_price=Decimal("50"), last_seen=timezone.now(),
    )
    values.update(fields)
    return CompetitorOffer.objects.create(**values)


def test_offer_scoped(two_accounts):
    a, b = two_accounts
    _offer(a, make_product(a), url="https://noon.com/a")
    _offer(b, make_product(b), url="https://noon.com/b")
    with pytest.raises(UnscopedQueryError):
        list(CompetitorOffer.objects.all())
    assert [o.url for o in CompetitorOffer.objects.for_account(a)] == ["https://noon.com/a"]


def test_offer_must_match_product_account(two_accounts):
    a, b = two_accounts
    with pytest.raises(ValidationError):
        _offer(a, make_product(b))


def test_offer_url_unique_per_product(two_accounts):
    a, _ = two_accounts
    product = make_product(a)
    _offer(a, product)
    with pytest.raises(IntegrityError), transaction.atomic():
        _offer(a, product)
    # The same URL on another product is fine.
    _offer(a, make_product(a, sku="SKU-2"))


def test_new_models_in_privacy_export(db):
    owned = set(owned_models())
    assert {CompetitorOffer, OfferPrice, MarketCheck, PriceAlertDismissal} <= owned


def test_check_and_dismissal_save(two_accounts):
    a, _ = two_accounts
    product = make_product(a)
    MarketCheck.objects.create(
        account=a, product=product, trigger="manual", status="done",
        started_at=timezone.now(), provider="fake",
    )
    PriceAlertDismissal.objects.create(
        account=a, listing=make_listing(product), cheapest_at_dismissal=Decimal("40"),
    )
