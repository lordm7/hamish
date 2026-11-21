"""Fee resolution, cost conversion and the engine adapter."""

from datetime import date
from decimal import Decimal as D

import pytest

from catalog.models import AccountFeeOverride
from catalog.services import (
    listing_breakdown,
    listing_target_price,
    resolve_fees,
    to_cost_inputs,
)
from pricing.engine import Target
from tests.factories import (
    channel,
    make_actual,
    make_cost,
    make_listing,
    make_product,
    make_schedule,
)

pytestmark = pytest.mark.django_db

ON = date(2026, 11, 21)


def test_resolve_prefers_category_then_default():
    default = make_schedule(category_code="", referral_pct=D("0.10"))
    kitchen = make_schedule(category_code="kitchen", referral_pct=D("0.12"))

    rule, schedule = resolve_fees(None, channel(), "kitchen", "", ON)
    assert schedule == kitchen
    assert rule.referral_pct == D("0.12")

    rule, schedule = resolve_fees(None, channel(), "toys", "", ON)
    assert schedule == default
    assert rule.referral_pct == D("0.10")


def test_resolve_prefers_matching_fulfilment_method():
    make_schedule(fulfilment_method="", fixed_fee=D("1"))
    fba = make_schedule(fulfilment_method="fba", fixed_fee=D("2"), bands=[(500, 30, 8)])
    rule, schedule = resolve_fees(None, channel(), "", "fba", ON)
    assert schedule == fba
    assert rule.fixed_fee == D("2")
    assert len(rule.bands) == 1
    assert rule.bands[0].fee == D("8")


def test_resolve_picks_latest_effective_schedule():
    make_schedule(effective_from=date(2025, 1, 1), referral_pct=D("0.10"))
    current = make_schedule(effective_from=date(2026, 6, 1), referral_pct=D("0.11"))
    make_schedule(effective_from=date(2027, 1, 1), referral_pct=D("0.99"))  # future

    rule, schedule = resolve_fees(None, channel(), "", "", ON)
    assert schedule == current
    assert rule.referral_pct == D("0.11")
    assert rule.verified_on == date(2026, 11, 1)


def test_account_override_replaces_fields(two_accounts):
    a, b = two_accounts
    make_schedule(referral_pct=D("0.15"), payment_pct=D("0.02"), fixed_fee=D("1"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="",
                                      referral_pct=D("0.08"))

    rule, _ = resolve_fees(a, channel(), "", "", ON)
    assert (rule.referral_pct, rule.payment_pct, rule.fixed_fee) == (D("0.08"), D("0.02"), D("1"))
    assert rule.sources["referral"] == "seller"
    assert rule.sources["payment"] == "table"

    # Another account (and the public calculator) never sees A's override.
    assert resolve_fees(b, channel(), "", "", ON)[0].referral_pct == D("0.15")
    assert resolve_fees(None, channel(), "", "", ON)[0].referral_pct == D("0.15")


def test_category_override_beats_channel_wide_override(two_accounts):
    a, _ = two_accounts
    make_schedule(category_code="kitchen")
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="",
                                      fixed_fee=D("3"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="kitchen",
                                      fixed_fee=D("4"))
    assert resolve_fees(a, channel(), "kitchen", "", ON)[0].fixed_fee == D("4")
    assert resolve_fees(a, channel(), "toys", "", ON)[0].fixed_fee == D("3")


def test_no_schedule_gives_incomplete_rule():
    rule, schedule = resolve_fees(None, channel("noon"), "", "", ON)
    assert schedule is None
    assert rule.referral_pct is None
    assert rule.complete is False
    assert rule.bands == ()
    assert set(rule.sources.values()) == {"unknown"}


def test_fx_conversion_usd_cost(two_accounts):
    a, _ = two_accounts
    cost = make_cost(make_product(a), purchase="10", inbound="1.01", currency="USD",
                     fx_rate_to_sar=D("3.75"), vat_inclusive=True)
    inputs = to_cost_inputs(cost)
    assert inputs.purchase == D("37.50")
    assert inputs.inbound_shipping == D("3.79")  # 3.7875 rounded to the halala
    assert inputs.customs == D("0.00")
    assert inputs.vat_inclusive is True


def test_no_cost_gives_zero_costs():
    inputs = to_cost_inputs(None)
    assert inputs.purchase == inputs.other == D("0")
    assert inputs.vat_inclusive is False


def _worked_example_listing(account):
    """The Task 2 worked example, built from database rows."""
    account.vat_registered = True
    account.save()
    make_schedule(referral_pct=D("0.15"))
    product = make_product(account)
    make_cost(product, purchase="40", inbound="5", customs="3", packaging="2")
    return make_listing(product, price="99", fulfilment_fee_override=D("12"))


def test_listing_breakdown_matches_engine_worked_example(two_accounts):
    a, _ = two_accounts
    b = listing_breakdown(_worked_example_listing(a), on=ON)
    assert (b.output_vat, b.net_revenue, b.referral_fee, b.profit) == (
        D("12.91"), D("86.09"), D("14.85"), D("9.24"))
    assert b.fee_sources["fulfilment"] == "seller"


def test_listing_target_price_meets_target(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    price = listing_target_price(listing, Target("profit_sar", D("9.24")))
    assert price is not None and price <= D("99")


def test_listing_uses_product_ads_and_returns(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    product = listing.product
    product.ad_cost_per_unit = D("5")
    product.return_rate_pct = D("8")
    product.cost_per_return = D("25")
    product.save()
    b = listing_breakdown(listing, on=ON)
    assert (b.ad_cost, b.returns_cost, b.profit) == (D("5.00"), D("2.00"), D("2.24"))


def test_fee_source_precedence(two_accounts):
    """actual beats override beats table; a value nobody knows is "unknown"."""
    a, _ = two_accounts
    make_schedule(referral_pct=D("0.15"), fixed_fee=D("1"), payment_pct=D("0.02"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="",
                                      referral_pct=D("0.10"), fixed_fee=D("2"))
    product = make_product(a)
    make_actual(product, referral_per_unit=D("9.50"))

    rule, _ = resolve_fees(a, channel(), "", "", ON, product=product)
    assert rule.sources == {"referral": "actual", "fixed": "seller", "payment": "table",
                            "fulfilment": "table"}

    b = listing_breakdown(make_listing(product, price="99"), on=ON)
    assert b.referral_fee == D("9.50")  # the actual amount, not 10% or 15% of 99
    assert b.fixed_fee == D("2.00")
    assert b.payment_fee == D("1.98")
    assert b.fee_sources["referral"] == "actual"

    # Without any schedule, components nobody knows are "unknown".
    rule, _ = resolve_fees(a, channel("noon"), "", "", ON, product=product)
    assert rule.sources == {"referral": "unknown", "fixed": "unknown", "payment": "unknown",
                            "fulfilment": "unknown"}


def test_latest_actual_with_a_value_wins_per_component(two_accounts):
    a, _ = two_accounts
    make_schedule()
    product = make_product(a)
    make_actual(product, period_end=date(2026, 9, 30), referral_per_unit=D("8"),
                payment_per_unit=D("1"))
    make_actual(product, period_end=date(2026, 10, 31), referral_per_unit=D("9"))
    rule, _ = resolve_fees(a, channel(), "", "", ON, product=product)
    assert rule.actual_referral_fee == D("9")  # newest summary
    assert rule.actual_payment_fee == D("1")  # newest summary that HAS a payment value
    assert rule.sources["payment"] == "actual"


def test_actual_fulfilment_beats_listing_override(two_accounts):
    a, _ = two_accounts
    make_schedule(bands=[(1000, 40, 8)])
    product = make_product(a, weight_g=500, longest_cm=D("20"))
    make_actual(product, fulfilment_per_unit=D("6.40"))
    listing = make_listing(product, fulfilment_fee_override=D("12"))
    b = listing_breakdown(listing, on=ON)
    assert b.fulfilment_fee == D("6.40")
    assert b.fee_sources["fulfilment"] == "actual"


def test_listing_override_beats_table_bands(two_accounts):
    a, _ = two_accounts
    make_schedule(bands=[(1000, 40, 8)])
    product = make_product(a, weight_g=500, longest_cm=D("20"))
    listing = make_listing(product, fulfilment_fee_override=D("12"))
    b = listing_breakdown(listing, on=ON)
    assert b.fulfilment_fee == D("12.00")
    assert b.fee_sources["fulfilment"] == "seller"

    listing.fulfilment_fee_override = None  # no seller value: the table band applies
    listing.save()
    b = listing_breakdown(listing, on=ON)
    assert b.fulfilment_fee == D("8")
    assert b.fee_sources["fulfilment"] == "table"


def test_public_calculator_ignores_actuals(two_accounts):
    a, _ = two_accounts
    make_schedule(referral_pct=D("0.15"))
    product = make_product(a)
    make_actual(product, referral_per_unit=D("1"))
    rule, _ = resolve_fees(None, channel(), "", "", ON, product=product)
    assert rule.sources["referral"] == "table"
    assert rule.actual_referral_fee is None


def test_actual_fees_never_cross_accounts(two_accounts):
    """Invariant (b), no pooling: B's real fees never change A's numbers."""
    a, b = two_accounts
    listing_a = _worked_example_listing(a)
    before = listing_breakdown(listing_a, on=ON)

    product_b = make_product(b, sku=listing_a.product.sku)  # same SKU, other seller
    make_actual(product_b, referral_per_unit=D("1"), fixed_per_unit=D("0"),
                payment_per_unit=D("0"), fulfilment_per_unit=D("0"))

    after = listing_breakdown(listing_a, on=ON)
    assert after == before
    assert after.profit == D("9.24")
    assert "actual" not in after.fee_sources.values()
