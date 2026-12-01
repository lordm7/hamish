"""Fee resolution, cost conversion and the engine adapter."""

from datetime import date
from decimal import Decimal as D

import pytest

from catalog.models import AccountFeeOverride
from catalog.services import (
    listing_breakdown,
    listing_breakdown_at,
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
    """For the fields it sets, the category row wins over the "All categories" row."""
    a, _ = two_accounts
    make_schedule(category_code="kitchen")
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="",
                                      fixed_fee=D("3"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="kitchen",
                                      fixed_fee=D("4"))
    assert resolve_fees(a, channel(), "kitchen", "", ON)[0].fixed_fee == D("4")
    assert resolve_fees(a, channel(), "toys", "", ON)[0].fixed_fee == D("3")


def test_override_fields_fall_back_one_by_one(two_accounts):
    """Category -> channel-wide -> table, per field: a kitchen-only referral rate keeps
    the seller's channel-wide payment rate, and the table's fixed fee."""
    a, _ = two_accounts
    make_schedule(referral_pct=D("0.15"), payment_pct=D("0"), fixed_fee=D("1"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="",
                                      referral_pct=D("0.12"), payment_pct=D("0.02"))
    AccountFeeOverride.objects.create(account=a, channel=channel(), category_code="kitchen",
                                      referral_pct=D("0.08"))
    rule, _ = resolve_fees(a, channel(), "kitchen", "", ON)
    assert (rule.referral_pct, rule.payment_pct, rule.fixed_fee) == (
        D("0.08"), D("0.02"), D("1"))
    assert (rule.sources["referral"], rule.sources["payment"], rule.sources["fixed"]) == (
        "seller", "seller", "table")


def test_salla_payment_gap_covered_by_override_completes(two_accounts):
    """Salla declares one gap (payment). When the seller enters it, nothing is unknown."""
    a, b = two_accounts
    make_schedule("salla", referral_pct=D("0"), payment_pct=None, complete=False,
                  gaps=["payment"])
    assert resolve_fees(a, channel("salla"), "", "", ON)[0].complete is False
    AccountFeeOverride.objects.create(account=a, channel=channel("salla"),
                                      payment_pct=D("0.025"))
    assert resolve_fees(a, channel("salla"), "", "", ON)[0].complete is True
    assert resolve_fees(b, channel("salla"), "", "", ON)[0].complete is False


def test_zid_stays_incomplete_until_the_fixed_fee_gap_is_covered(two_accounts):
    """zid charges "x% + 1 SAR": the 1 SAR is a declared gap although fixed_fee is 0."""
    a, _ = two_accounts
    make_schedule("zid", referral_pct=None, payment_pct=None, complete=False,
                  gaps=["referral", "payment", "fixed"])
    rule, _ = resolve_fees(a, channel("zid"), "", "", ON)
    assert rule.sources["fixed"] == "unknown"  # never a silent 0 from the table

    override = AccountFeeOverride.objects.create(
        account=a, channel=channel("zid"), referral_pct=D("0"), payment_pct=D("0.023"))
    rule, _ = resolve_fees(a, channel("zid"), "", "", ON)
    assert rule.complete is False
    assert rule.sources["fixed"] == "unknown"

    override.fixed_fee = D("1")
    override.save()
    rule, _ = resolve_fees(a, channel("zid"), "", "", ON)
    assert rule.complete is True
    assert (rule.fixed_fee, rule.sources["fixed"]) == (D("1"), "seller")


def test_incomplete_row_without_gaps_never_completes(two_accounts):
    """noon's "some exceptions apply" rows: values present, gaps empty. We cannot tell
    what the exceptions are, so no override can make the row complete."""
    a, _ = two_accounts
    make_schedule("noon", category_code="apparel", referral_pct=D("0.27"),
                  payment_pct=D("0"), complete=False, gaps=[])
    AccountFeeOverride.objects.create(account=a, channel=channel("noon"),
                                      category_code="apparel", referral_pct=D("0.20"),
                                      payment_pct=D("0"), fixed_fee=D("0"))
    assert resolve_fees(a, channel("noon"), "apparel", "", ON)[0].complete is False


def test_completeness_is_declared_not_guessed_from_nulls(two_accounts):
    """A null rate without a declared gap: filling it does not complete the table."""
    a, _ = two_accounts
    make_schedule("zid", referral_pct=D("0"), payment_pct=None, complete=False, gaps=[])
    AccountFeeOverride.objects.create(account=a, channel=channel("zid"),
                                      payment_pct=D("0.02"))
    assert resolve_fees(a, channel("zid"), "", "", ON)[0].complete is False


def test_category_default_note_only_where_the_channel_has_categories():
    make_schedule("salla", referral_pct=D("0"), payment_pct=D("0.02"))
    rule, _ = resolve_fees(None, channel("salla"), "kitchen", "", ON)
    assert rule.category_default_used is False  # Salla has one rate for everything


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
    assert listing_target_price(listing, Target("margin_pct", D("20"))) == D("113.62")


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
                            "fulfilment": "none"}  # self-ship, no bands: not charged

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


# --- Fix round 1 ---------------------------------------------------------------------


def test_fba_bands_come_from_the_fba_schedule(two_accounts):
    """Per-category referral rows (any method) must not hide the channel's FBA size bands."""
    a, _ = two_accounts
    make_schedule(category_code="kitchen", referral_pct=D("0.12"))
    make_schedule(category_code="", fulfilment_method="fba", bands=[(1000, 40, 8)])
    product = make_product(a, category_code="kitchen", weight_g=500, longest_cm=D("20"))
    b = listing_breakdown(make_listing(product, fulfilment_method="fba"), on=ON)
    assert b.referral_fee == D("11.88")  # 12% from the kitchen row
    assert (b.fulfilment_fee, b.fulfilment_method) == (D("8.00"), "band")
    assert b.fee_sources["fulfilment"] == "table"
    assert "fees_incomplete" not in b.warnings


def test_category_fba_bands_beat_default_fba_bands(two_accounts):
    make_schedule(category_code="", fulfilment_method="fba", bands=[(1000, 40, 8)])
    make_schedule(category_code="kitchen", fulfilment_method="fba", bands=[(1000, 40, 9)])
    rule, _ = resolve_fees(None, channel(), "kitchen", "fba", ON)
    assert [band.fee for band in rule.bands] == [D("9")]


def test_requested_method_without_bands_is_unknown(two_accounts):
    a, _ = two_accounts
    make_schedule(category_code="kitchen")  # referral only, no bands anywhere
    product = make_product(a, category_code="kitchen", weight_g=500, longest_cm=D("20"))
    b = listing_breakdown(make_listing(product, fulfilment_method="fba"), on=ON)
    assert b.fulfilment_fee == D("0")
    assert b.fee_sources["fulfilment"] == "unknown"
    assert "fees_incomplete" in b.warnings


def test_breakdown_uses_cost_in_effect_on_the_date(two_accounts):
    a, _ = two_accounts
    make_schedule()
    product = make_product(a)
    make_cost(product, purchase="40", effective_from=date(2026, 1, 1))
    make_cost(product, purchase="80", effective_from=date(2027, 6, 1))
    listing = make_listing(product, fulfilment_fee_override=D("0"))
    assert listing_breakdown(listing, on=date(2026, 11, 21)).landed_cost == D("40.00")
    assert listing_breakdown(listing, on=date(2027, 7, 1)).landed_cost == D("80.00")
    assert listing_breakdown(listing, on=date(2025, 12, 31)).landed_cost == D("0.00")


def test_target_search_scales_actual_referral_with_price(two_accounts):
    """An actual 14.85 on a 99.00 listing acts as 15% while searching for a price."""
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    make_actual(listing.product, referral_per_unit=D("14.85"))
    # The normal breakdown uses the amount as is.
    b = listing_breakdown(listing, on=ON)
    assert (b.referral_fee, b.fee_sources["referral"]) == (D("14.85"), "actual")
    # Searching: 15% of each candidate price, so the same answer as the 15% table.
    assert listing_target_price(listing, Target("margin_pct", D("20"))) == D("113.62")


def test_target_search_actual_payment_scales_too(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)  # table: 15% referral, 0% payment
    make_actual(listing.product, referral_per_unit=D("14.85"), payment_per_unit=D("1.98"))
    with_payment = listing_target_price(listing, Target("margin_pct", D("20")))
    assert with_payment > D("113.62")  # 2% payment now grows with the price


def test_target_search_ignores_actuals_when_listing_price_is_zero(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    listing.price = D("0")
    listing.save()
    # A tiny actual referral would give a much lower price if it were (wrongly) used.
    make_actual(listing.product, referral_per_unit=D("0.01"))
    # Falls back to the 15% table, so the worked-example answer.
    assert listing_target_price(listing, Target("margin_pct", D("20"))) == D("113.62")


def test_self_ship_without_bands_is_not_charged_not_table(two_accounts):
    """Self-ship with no size bands: fulfilment 0 with source "none", and no warning."""
    a, _ = two_accounts
    make_schedule()  # referral only, no bands anywhere
    b = listing_breakdown(make_listing(make_product(a), price="99"), on=ON)
    assert b.fulfilment_fee == D("0")
    assert b.fee_sources["fulfilment"] == "none"
    assert "fees_incomplete" not in b.warnings


# --- Fix round (Task 11): a requested category that falls back to the channel default ---


def test_category_falling_back_to_default_is_flagged():
    """noon "laptops" only has fbn/fbp rows; self-ship (method "") finds only the
    channel default. The rule says so, and the engine turns it into a warning."""
    from pricing.engine import CostInputs, ListingInputs, breakdown

    make_schedule(channel_code="noon", referral_pct=D("0.14"))
    make_schedule(channel_code="noon", category_code="laptops", fulfilment_method="fbp",
                  referral_pct=D("0.065"))
    rule, schedule = resolve_fees(None, channel("noon"), "laptops", "", ON)
    assert schedule.category_code == ""
    assert rule.referral_pct == D("0.14")
    assert rule.category_default_used is True
    result = breakdown(ListingInputs(D("100"), None, None, None, D("0")),
                       CostInputs(D("10"), D("0"), D("0"), D("0"), D("0"), False), rule, True)
    assert "category_default_used" in result.warnings


def test_category_with_its_own_row_is_not_flagged():
    make_schedule(referral_pct=D("0.10"))
    make_schedule(category_code="apparel", referral_pct=D("0.15"))
    rule, _ = resolve_fees(None, channel(), "apparel", "", ON)
    assert rule.category_default_used is False
    rule, _ = resolve_fees(None, channel(), "apparel", "fba", ON)  # Amazon FBA unchanged
    assert rule.referral_pct == D("0.15")
    assert rule.category_default_used is False


def test_no_category_requested_is_not_flagged():
    make_schedule(referral_pct=D("0.10"))
    rule, _ = resolve_fees(None, channel(), "", "", ON)
    assert rule.category_default_used is False


# --- Final review: the "other" channel and the physical shop ----------------------------


@pytest.mark.real_fees  # uses the researched tables (loaded once per session)
def test_other_channel_is_unknown_until_the_seller_enters_fees(two_accounts):
    """Hamish has no fee table for "other" marketplaces: never a silent verified 0."""
    a, _ = two_accounts
    listing = make_listing(make_product(a), channel_code="other", price="99")
    b = listing_breakdown(listing, on=ON)
    assert "fees_incomplete" in b.warnings
    assert {b.fee_sources[c] for c in ("referral", "payment", "fixed")} == {"unknown"}

    # The seller's "All categories" rates cover every declared gap: complete.
    AccountFeeOverride.objects.create(
        account=a, channel=channel("other"), referral_pct=D("0.10"),
        payment_pct=D("0.02"), fixed_fee=D("1.00"),
    )
    b = listing_breakdown(listing, on=ON)
    assert "fees_incomplete" not in b.warnings
    assert {b.fee_sources[c] for c in ("referral", "payment", "fixed")} == {"seller"}
    assert (b.referral_fee, b.payment_fee, b.fixed_fee) == (D("9.90"), D("1.98"), D("1.00"))


def test_physical_shop_fees_are_not_charged_not_table(two_accounts):
    """A physical shop has no platform: its zero fees are "none", not a fee-table value."""
    a, _ = two_accounts
    make_schedule(channel_code="physical", referral_pct=D("0"), source_url="")
    rule, _schedule = resolve_fees(a, channel("physical"), "", "", ON)
    assert rule.sources == dict.fromkeys(("referral", "fixed", "payment", "fulfilment"), "none")
    b = listing_breakdown(make_listing(make_product(a), channel_code="physical"), on=ON)
    assert "fees_incomplete" not in b.warnings


def test_physical_shop_card_terminal_fee_override_wins(two_accounts):
    a, _ = two_accounts
    make_schedule(channel_code="physical", referral_pct=D("0"), source_url="")
    AccountFeeOverride.objects.create(account=a, channel=channel("physical"),
                                      payment_pct=D("0.015"))
    rule, _schedule = resolve_fees(a, channel("physical"), "", "", ON)
    assert rule.sources["payment"] == "seller"
    assert rule.payment_pct == D("0.015")
    assert rule.sources["referral"] == "none"


# --- Task 4: price-split bands and noon FBP. Band numbers are EXAMPLE VALUES, not real fees. ---


def test_price_split_bands_reach_the_engine():
    from pricing.engine import CostInputs, ListingInputs, breakdown

    make_schedule(fulfilment_method="fba", bands=[
        (1000, 50, "5", None, "25"),      # example: price <= 25
        (1000, 50, "7", "25", None),      # example: price > 25
    ])
    rule, _ = resolve_fees(None, channel(), "", "fba", ON)
    costs = CostInputs(D("1"), D("0"), D("0"), D("0"), D("0"), False)

    def fee(price):
        return breakdown(ListingInputs(D(price), 300, D("20"), None, D("0")),
                         costs, rule, True).fulfilment_fee

    assert (fee("20"), fee("30")) == (D("5"), D("7"))


def test_fbp_choice_unknown_without_data():
    """noon FBP with no fulfilment table: unknown, with the usual warning (never a silent 0)."""
    from pricing.engine import CostInputs, ListingInputs, breakdown

    make_schedule(channel_code="noon", fulfilment_method="fbp")  # referral row, no bands
    rule, _ = resolve_fees(None, channel("noon"), "", "fbp", ON)
    assert rule.sources["fulfilment"] == "unknown"
    b = breakdown(ListingInputs(D("100"), None, None, None, D("0")),
                  CostInputs(D("10"), D("0"), D("0"), D("0"), D("0"), False), rule, True)
    assert b.fee_sources["fulfilment"] == "unknown"
    assert "fees_incomplete" in b.warnings


def test_listing_breakdown_at_uses_other_price(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    # At the listing's own price it is the same breakdown.
    assert listing_breakdown_at(listing, listing.price, on=ON) == listing_breakdown(listing, on=ON)
    # At another price the referral fee (15%) follows the price.
    assert listing_breakdown_at(listing, D("200"), on=ON).referral_fee == D("30.00")


def test_listing_breakdown_at_scales_actual_referral_with_price(two_accounts):
    a, _ = two_accounts
    listing = _worked_example_listing(a)
    make_actual(listing.product, referral_per_unit=D("14.85"))  # 15% of 99
    # The listing's own price still pays the actual amount; double the price doubles it.
    assert listing_breakdown_at(listing, D("99"), on=ON).referral_fee == D("14.85")
    assert listing_breakdown_at(listing, D("198"), on=ON).referral_fee == D("29.70")


# --- Shipping the seller has not entered, and products with no category ---------------


def test_self_ship_without_shipping_cost_is_unknown(two_accounts):
    from catalog.services import shipping_for_engine

    a, _ = two_accounts
    make_schedule(referral_pct=D("0.10"))
    product = make_product(a)
    make_cost(product, purchase="40")
    listing = make_listing(product, price="99", own_shipping=None)  # self-ship, not entered
    assert shipping_for_engine(listing) is None
    assert "shipping_unknown" in listing_breakdown(listing, on=ON).warnings


def test_entered_zero_shipping_is_a_real_answer(two_accounts):
    a, _ = two_accounts
    make_schedule(referral_pct=D("0.10"))
    listing = make_listing(make_product(a), price="99", own_shipping=D("0"))
    assert "shipping_unknown" not in listing_breakdown(listing, on=ON).warnings


@pytest.mark.parametrize(("channel_code", "method"), [("amazon_sa", "fba"), ("physical", "")])
def test_nobody_ships_so_empty_shipping_is_zero(two_accounts, channel_code, method):
    """FBA: the marketplace ships it. A physical shop: the customer takes it home."""
    from catalog.services import shipping_for_engine

    a, _ = two_accounts
    listing = make_listing(make_product(a), channel_code, fulfilment_method=method,
                           own_shipping=None)
    assert shipping_for_engine(listing) == D("0")


def test_dashboard_row_with_unknown_shipping_is_at_most(two_accounts):
    from catalog.services import all_dashboard_rows

    a, _ = two_accounts
    make_schedule(referral_pct=D("0.10"))
    product = make_product(a)
    make_cost(product, purchase="10")
    make_listing(product, price="99", own_shipping=None)
    (row,) = all_dashboard_rows(a, ON)
    assert row.upper_bound is True
    assert row.status == "nocost"


def test_no_category_chosen_is_flagged_where_categories_matter():
    make_schedule(referral_pct=D("0.10"))
    make_schedule(category_code="beauty", referral_pct=D("0.08"))
    rule, _ = resolve_fees(None, channel(), "", "", ON)
    assert rule.category_not_chosen is True
    rule, _ = resolve_fees(None, channel(), "beauty", "", ON)
    assert rule.category_not_chosen is False


def test_no_category_is_fine_where_the_channel_has_one_rate():
    make_schedule(channel_code="salla", referral_pct=D("0"))
    rule, _ = resolve_fees(None, channel("salla"), "", "", ON)
    assert rule.category_not_chosen is False
