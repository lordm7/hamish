from datetime import date
from decimal import Decimal as D

import pytest

from pricing.engine import CostInputs, FeeRule, FulfilmentBand, ListingInputs, breakdown


def L(price="99", override=None, weight=None, longest=None, own_shipping="0",
      ads="0", return_rate="0", cost_per_return="0"):
    """Build a ListingInputs with sensible defaults."""
    return ListingInputs(
        price=D(price),
        weight_g=weight,
        longest_cm=None if longest is None else D(longest),
        fulfilment_fee_override=None if override is None else D(override),
        own_shipping=D(own_shipping),
        ad_cost_per_unit=D(ads),
        return_rate_pct=D(return_rate),
        cost_per_return=D(cost_per_return),
    )


def C(purchase, inbound, customs, packaging, other, vat_inclusive=False):
    return CostInputs(D(str(purchase)), D(str(inbound)), D(str(customs)),
                      D(str(packaging)), D(str(other)), vat_inclusive)


def F(referral_pct=None, min_fee="0", fixed="0", payment="0", bands=(),
      verified_on=None, complete=True, sources=None):
    return FeeRule(
        referral_pct=referral_pct,
        min_referral_fee=D(min_fee),
        fixed_fee=D(fixed),
        payment_pct=D(payment),
        bands=tuple(bands),
        verified_on=verified_on,
        complete=complete,
        sources=sources,
    )


def worked(vat_registered, **listing):
    return breakdown(L(override="12", **listing), C(40, 5, 3, 2, 0),
                     F(referral_pct=D("0.15")), vat_registered=vat_registered)


def test_registered_worked_example():
    b = worked(True)
    assert (b.output_vat, b.net_revenue, b.referral_fee, b.profit) == (
        D("12.91"), D("86.09"), D("14.85"), D("9.24"))
    assert (b.margin_pct, b.roi_pct, b.fulfilment_method) == (D("10.73"), D("18.48"), "manual")
    assert b.fee_vat_cost == D("0")
    assert b.landed_cost == D("50.00")


def test_unregistered_worked_example():
    b = worked(False)
    assert (b.fee_vat_cost, b.profit, b.margin_pct, b.roi_pct) == (
        D("4.03"), D("18.12"), D("18.30"), D("36.24"))
    assert (b.output_vat, b.net_revenue) == (D("0"), D("99"))


def test_vat_inclusive_costs_are_reduced_when_registered():
    b = breakdown(L(override="12"), C("57.50", 0, 0, 0, 0, vat_inclusive=True),
                  F(referral_pct=D("0.15")), vat_registered=True)
    assert b.landed_cost == D("50.00")


def test_vat_inclusive_costs_unchanged_when_unregistered():
    b = breakdown(L(override="12"), C("57.50", 0, 0, 0, 0, vat_inclusive=True),
                  F(referral_pct=D("0.15")), vat_registered=False)
    assert b.landed_cost == D("57.50")


def test_min_referral_fee_applies():
    b = breakdown(L(price="10", override="0"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), min_fee="5"), vat_registered=True)
    assert b.referral_fee == D("5.00")


def test_band_selected_by_weight_and_size():
    bands = [
        FulfilmentBand(1000, D("50"), D("12")),
        FulfilmentBand(500, D("30"), D("8")),
        FulfilmentBand(200, D("20"), D("5")),   # too light a limit for 300 g
    ]
    b = breakdown(L(weight=300, longest="20"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), bands=bands), vat_registered=True)
    assert (b.fulfilment_fee, b.fulfilment_method) == (D("8"), "band")
    assert b.fee_sources["fulfilment"] == "table"


def test_band_size_too_big_is_missing():
    bands = [FulfilmentBand(1000, D("30"), D("8"))]
    b = breakdown(L(weight=300, longest="60"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), bands=bands), vat_registered=True)
    assert b.fulfilment_method == "missing"


def test_missing_band_data_warns():
    bands = [FulfilmentBand(1000, D("50"), D("12"))]
    b = breakdown(L(weight=None), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), bands=bands), vat_registered=True)
    assert b.fulfilment_fee == D("0")
    assert b.fulfilment_method == "missing"
    assert "fulfilment_fee_missing" in b.warnings
    assert b.fee_sources["fulfilment"] == "unknown"
    assert "fees_incomplete" in b.warnings


def test_no_bands_is_none_method():
    b = breakdown(L(), C(0, 0, 0, 0, 0), F(referral_pct=D("0.15")), vat_registered=True)
    assert b.fulfilment_method == "none"
    assert b.fee_sources["fulfilment"] == "table"
    assert b.warnings == ()


def test_override_beats_bands_and_is_seller_sourced():
    bands = [FulfilmentBand(1000, D("50"), D("12"))]
    b = breakdown(L(override="3", weight=100, longest="10"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), bands=bands), vat_registered=True)
    assert (b.fulfilment_fee, b.fulfilment_method) == (D("3"), "manual")
    assert b.fee_sources["fulfilment"] == "seller"


def test_incomplete_fee_rule_warns():
    b = breakdown(L(override="0"), C(0, 0, 0, 0, 0), F(referral_pct=None), vat_registered=True)
    assert b.warnings.count("fees_incomplete") == 1
    assert b.referral_fee == D("0")
    assert b.fee_sources["referral"] == "unknown"


def test_complete_false_warns_once():
    b = breakdown(L(override="0"), C(0, 0, 0, 0, 0),
                  F(referral_pct=None, complete=False), vat_registered=True)
    assert b.warnings.count("fees_incomplete") == 1


def test_zero_price_and_zero_costs_no_crash():
    b = breakdown(L(price="0", override="0"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15")), vat_registered=True)
    assert b.margin_pct is None
    assert b.roi_pct is None


def test_loss_is_negative_profit():
    b = breakdown(L(price="20", override="0"), C(50, 0, 0, 0, 0),
                  F(referral_pct=D("0.15")), vat_registered=True)
    assert b.profit < 0


def test_ads_and_returns_worked_example():
    b = worked(True, ads="5", return_rate="8", cost_per_return="25")
    assert (b.ad_cost, b.returns_cost, b.profit, b.margin_pct) == (
        D("5.00"), D("2.00"), D("2.24"), D("2.60"))


def test_ads_and_returns_unregistered():
    b = worked(False, ads="5", return_rate="8", cost_per_return="25")
    assert (b.profit, b.margin_pct) == (D("11.12"), D("11.23"))


def test_zero_ads_returns_reproduce_v1():
    b = worked(True, ads="0", return_rate="0", cost_per_return="0")
    assert b.profit == D("9.24")


@pytest.mark.parametrize("rate", ["101", "-1"])
def test_return_rate_out_of_range_raises(rate):
    with pytest.raises(ValueError):
        worked(True, return_rate=rate)


def test_fee_sources_passed_through():
    sources = {"referral": "actual", "fixed": "table", "payment": "unknown",
               "fulfilment": "table"}
    b = breakdown(L(override="12"), C(0, 0, 0, 0, 0),
                  F(referral_pct=D("0.15"), sources=sources, verified_on=date(2026, 11, 1)),
                  vat_registered=True)
    assert b.fee_sources == {"referral": "actual", "fixed": "table", "payment": "unknown",
                             "fulfilment": "seller",   # override always means seller
                             "returns": "seller"}
    assert b.warnings.count("fees_incomplete") == 1
    assert b.verified_on == date(2026, 11, 1)


def test_default_sources_derived():
    b = breakdown(L(), C(0, 0, 0, 0, 0), F(referral_pct=D("0.15")), vat_registered=True)
    assert b.fee_sources == {"referral": "table", "fixed": "table", "payment": "table",
                             "fulfilment": "table", "returns": "seller"}
    b2 = breakdown(L(override="1"), C(0, 0, 0, 0, 0), F(referral_pct=None), vat_registered=True)
    assert b2.fee_sources["referral"] == "unknown"


def test_three_decimal_price_gives_halala_rounded_profit():
    b = worked(True, price="99.004")
    assert b.profit == b.profit.quantize(D("0.01"))
    assert -b.profit.as_tuple().exponent == 2


@pytest.mark.parametrize("rate", ["0", "100"])
def test_return_rate_boundaries_accepted(rate):
    b = worked(True, return_rate=rate, cost_per_return="25")
    assert b.returns_cost == (D("25.00") if rate == "100" else D("0.00"))


def test_actual_amounts_replace_table_values():
    """Per-unit amounts from the seller's real fee reports replace the computed ones."""
    fees = FeeRule(
        referral_pct=D("0.15"), min_referral_fee=D("0"), fixed_fee=D("0"),
        payment_pct=D("0.02"), bands=(FulfilmentBand(1000, D("40"), D("8")),),
        verified_on=None, complete=True,
        sources={"referral": "actual", "fixed": "table", "payment": "actual",
                 "fulfilment": "actual"},
        actual_referral_fee=D("9.50"), actual_payment_fee=D("1.10"),
        actual_fulfilment_fee=D("6.40"),
    )
    # The actual fulfilment amount beats even the seller's override.
    b = breakdown(L(override="12", weight=500, longest="20"), C(0, 0, 0, 0, 0), fees,
                  vat_registered=True)
    assert (b.referral_fee, b.payment_fee, b.fulfilment_fee) == (
        D("9.50"), D("1.10"), D("6.40"))
    assert b.fulfilment_method == "actual"
    assert b.fee_sources == {"referral": "actual", "fixed": "table", "payment": "actual",
                             "fulfilment": "actual", "returns": "seller"}
    assert "fees_incomplete" not in b.warnings


def test_actual_referral_without_pct_is_not_incomplete():
    fees = F(referral_pct=None, sources={"referral": "actual"})
    fees = FeeRule(**{**fees.__dict__, "actual_referral_fee": D("5")})
    b = breakdown(L(override="0"), C(0, 0, 0, 0, 0), fees, vat_registered=True)
    assert b.referral_fee == D("5.00")
    assert "fees_incomplete" not in b.warnings


# --- Price-split bands (Task 4). The fee numbers below are EXAMPLE VALUES for the tests,
# NOT real marketplace fees. Rule: min_price is exclusive ("above"), max_price inclusive. ---

EXAMPLE_SPLIT_BANDS = (
    FulfilmentBand(1000, D("50"), D("5"), max_price=D("25")),     # example: price <= 25
    FulfilmentBand(1000, D("50"), D("7"), min_price=D("25")),     # example: price > 25
)


def fulfilment_at(price, bands=EXAMPLE_SPLIT_BANDS, weight=300, longest="20"):
    return breakdown(L(price=price, weight=weight, longest=longest), C(0, 0, 0, 0, 0),
                     F(referral_pct=D("0.15"), bands=bands), vat_registered=True)


def test_band_picked_by_price_below_and_above_split():
    assert fulfilment_at("25").fulfilment_fee == D("5")        # exactly 25 is "up to 25"
    assert fulfilment_at("10").fulfilment_fee == D("5")
    assert fulfilment_at("25.01").fulfilment_fee == D("7")
    assert fulfilment_at("100").fulfilment_fee == D("7")
    assert fulfilment_at("100").fulfilment_method == "band"


def test_band_without_price_range_ignores_price():
    bands = (FulfilmentBand(1000, D("50"), D("8")),)
    assert fulfilment_at("1", bands=bands).fulfilment_fee == D("8")
    assert fulfilment_at("5000", bands=bands).fulfilment_fee == D("8")


def test_missing_band_still_unknown():
    """Only a band for prices above 25: a 10 SAR listing has no band, so it is unknown."""
    bands = (FulfilmentBand(1000, D("50"), D("7"), min_price=D("25")),)
    b = fulfilment_at("10", bands=bands)
    assert (b.fulfilment_fee, b.fulfilment_method) == (D("0"), "missing")
    assert b.fee_sources["fulfilment"] == "unknown"
    assert "fulfilment_fee_missing" in b.warnings and "fees_incomplete" in b.warnings


# --- Shipping the seller has not entered yet (own_shipping=None) -----------------------


def test_unknown_shipping_counts_as_zero_and_warns():
    known = breakdown(L(own_shipping="0"), C(40, 0, 0, 0, 0), F(referral_pct=D("0.10")),
                      vat_registered=False)
    listing = ListingInputs(price=D("99"), weight_g=None, longest_cm=None,
                            fulfilment_fee_override=None, own_shipping=None)
    unknown = breakdown(listing, C(40, 0, 0, 0, 0), F(referral_pct=D("0.10")),
                        vat_registered=False)
    assert unknown.own_shipping == D("0")
    assert unknown.profit == known.profit  # same number, but only an upper bound
    assert "shipping_unknown" in unknown.warnings
    assert "shipping_unknown" not in known.warnings
    assert "fees_incomplete" not in unknown.warnings  # shipping is a cost, not a fee


def test_category_not_chosen_rule_adds_a_note():
    rule = FeeRule(referral_pct=D("0.10"), min_referral_fee=D("0"), fixed_fee=D("0"),
                   payment_pct=D("0"), bands=(), verified_on=None, complete=True,
                   category_not_chosen=True)
    b = breakdown(L(), C(40, 0, 0, 0, 0), rule, vat_registered=False)
    assert "category_not_chosen" in b.warnings
    assert "fees_incomplete" not in b.warnings  # a note, not an unknown fee
