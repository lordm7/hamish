"""Shared setup: an account with at least one row in every account-owned model."""

from datetime import date
from decimal import Decimal

from catalog.models import AccountFeeOverride
from integrations.models import OrderLine, StoreConnection
from privacy.services import owned_models
from tests.factories import (
    channel,
    make_actual,
    make_cost,
    make_listing,
    make_product,
)

TOKEN = "super-secret-access-token"
REFRESH = "super-secret-refresh-token"


def fill_account(account, merchant_id="m1", sku="SKU-1"):
    """Rows in the catalog and integrations models (test-only models get one too)."""
    product = make_product(account, sku=sku)
    make_cost(product, purchase="10")
    make_listing(product)
    make_actual(product, referral_per_unit=Decimal("1.00"))
    AccountFeeOverride.objects.create(account=account, channel=channel("noon"),
                                      referral_pct=Decimal("0.1"))
    StoreConnection.objects.create(account=account, provider="salla", merchant_id=merchant_id,
                                   access_token=TOKEN, refresh_token=REFRESH)
    OrderLine.objects.create(account=account, provider="salla", external_order_id="1",
                             external_item_id="1", product=product, channel=channel("salla"),
                             ordered_on=date(2026, 11, 1), unit_price_ex_vat=Decimal("5"))
    for model in owned_models():
        if model._meta.app_label == "scoping_app" and model._meta.model_name == "widget":
            model.objects.create(account=account, name=f"w-{sku}")
    return product
