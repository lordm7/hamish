"""Small helper functions that create test data.

Plain functions (no factory_boy dependency): easy to read and enough for now.
"""

from django.contrib.auth import get_user_model

from accounts.models import Account, Membership

DEFAULT_PASSWORD = "a-Strong-pass-123"


def make_user(email="seller@example.com", password=DEFAULT_PASSWORD):
    """Create a user. allauth logs in by email; the username is just filled in."""
    User = get_user_model()
    return User.objects.create_user(username=email, email=email, password=password)


def make_account(name="Shop", user=None, role="owner"):
    """Create an Account, and a Membership for `user` if one is given."""
    account = Account.objects.create(name=name)
    if user is not None:
        Membership.objects.create(user=user, account=account, role=role)
    return account


# --- Catalog ---------------------------------------------------------------------------
# Imported inside each function so the accounts tests do not need the catalog app.


def channel(code="amazon_sa"):
    """One of the 7 channels seeded by catalog/migrations/0001_initial.py."""
    from catalog.models import Channel

    return Channel.objects.get(code=code)


def make_schedule(channel_code="amazon_sa", category_code="", fulfilment_method="",
                  effective_from=None, bands=(), **fields):
    """A FeeSchedule (global, not owned). `bands` is a list of (max_g, max_cm, fee) or
    (max_g, max_cm, fee, min_price, max_price) for a price-split band."""
    from datetime import date
    from decimal import Decimal

    from catalog.models import FeeSchedule

    values = {
        "referral_pct": Decimal("0.15"),
        "payment_pct": Decimal("0"),  # a known 0, not "unknown" (null)
        "source_url": "https://example.com/fees",
        "verified_on": date(2026, 11, 1),
        "complete": True,
    }
    values.update(fields)
    schedule = FeeSchedule.objects.create(
        channel=channel(channel_code),
        category_code=category_code,
        fulfilment_method=fulfilment_method,
        effective_from=effective_from or date(2026, 1, 1),
        **values,
    )
    for max_g, max_cm, fee, *price_range in bands:
        min_price, max_price = price_range or (None, None)
        schedule.bands.create(
            max_weight_g=max_g, max_longest_cm=Decimal(str(max_cm)), fee=Decimal(str(fee)),
            min_price=None if min_price is None else Decimal(str(min_price)),
            max_price=None if max_price is None else Decimal(str(max_price)),
        )
    return schedule


def make_product(account, sku="SKU-1", name_en="Kettle", **fields):
    from catalog.models import Product

    return Product.objects.create(account=account, sku=sku, name_en=name_en, **fields)


def make_cost(product, purchase="0", inbound="0", customs="0", packaging="0", other="0",
              effective_from=None, **fields):
    from datetime import date
    from decimal import Decimal

    from catalog.models import ProductCost

    return ProductCost.objects.create(
        account=product.account,
        product=product,
        purchase=Decimal(purchase),
        inbound_shipping=Decimal(inbound),
        customs=Decimal(customs),
        packaging=Decimal(packaging),
        other=Decimal(other),
        effective_from=effective_from or date(2026, 1, 1),
        **fields,
    )


def make_listing(product, channel_code="amazon_sa", price="99", **fields):
    from decimal import Decimal

    from catalog.models import Listing

    # Shipping 0 unless a test says otherwise: an empty shipping cost (None) now means
    # "not entered yet" and makes a self-ship profit "at most" (tests that check that
    # pass own_shipping=None on purpose).
    fields.setdefault("own_shipping", Decimal("0"))
    return Listing.objects.create(
        account=product.account, product=product, channel=channel(channel_code),
        price=Decimal(price), **fields,
    )


def make_actual(product, channel_code="amazon_sa", period_end=None, **per_unit):
    """An ActualFeeSummary; pass e.g. referral_per_unit=Decimal("9.50")."""
    from datetime import date

    from catalog.models import ActualFeeSummary

    end = period_end or date(2026, 10, 31)
    return ActualFeeSummary.objects.create(
        account=product.account, product=product, channel=channel(channel_code),
        period_start=end.replace(day=1), period_end=end, units=10, **per_unit,
    )
