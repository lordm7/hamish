"""pricing.market.market_verdict: the pure verdict rules (target margin 20%)."""

from dataclasses import replace
from decimal import Decimal as D

from pricing.engine import CostInputs, FeeRule, ListingInputs, breakdown
from pricing.market import market_verdict

TARGET = D("20")


def at(price, profit, margin):
    """A Breakdown at `price` with the given profit and margin (other lines do not matter)."""
    listing = ListingInputs(price=D(price), weight_g=None, longest_cm=None,
                            fulfilment_fee_override=D("0"), own_shipping=D("0"),
                            ad_cost_per_unit=D("0"), return_rate_pct=D("0"),
                            cost_per_return=D("0"))
    costs = CostInputs(D("0"), D("0"), D("0"), D("0"), D("0"), vat_inclusive=False)
    fees = FeeRule(referral_pct=D("0"), min_referral_fee=D("0"), fixed_fee=D("0"),
                   payment_pct=D("0"), bands=(), verified_on=None, complete=True)
    base = breakdown(listing, costs, fees, False)
    return replace(base, profit=D(profit), margin_pct=None if margin is None else D(margin))


def test_no_prices_is_nodata():
    v = market_verdict(D("99"), None, None, TARGET, False)
    assert v.kind == "nodata"
    assert v.competitor_price is None
    assert not v.can_set_price


def test_equal_price_is_best_without_headroom():
    v = market_verdict(D("99"), D("99"), at("99", "20", "25"), TARGET, False,
                       at_listing=at("99", "20", "25"))
    assert v.kind == "best"
    assert v.competitor_price == D("99")
    assert v.headroom_price is None and v.headroom_gain is None
    assert not v.can_set_price


def test_best_with_headroom():
    v = market_verdict(D("115"), D("124"), at("124", "30", "30"), TARGET, False,
                       at_headroom=at("123", "29", "29"), at_listing=at("115", "21", "22"))
    assert v.kind == "best"
    assert v.headroom_price == D("123")
    assert v.headroom_gain == D("8")  # 29 - 21
    assert v.profit == D("21")


def test_best_upper_bound_has_no_headroom():
    v = market_verdict(D("115"), D("124"), at("124", "30", "30"), TARGET, True,
                       at_headroom=at("123", "29", "29"), at_listing=at("115", "21", "22"))
    assert v.kind == "best"
    assert v.headroom_price is None and v.headroom_gain is None
    assert v.upper_bound


def test_cheaper_meets_target_can_set_price():
    v = market_verdict(D("120"), D("110"), at("110", "20", "21"), TARGET, False)
    assert v.kind == "cheaper"
    assert v.can_set_price
    assert (v.profit, v.margin_pct) == (D("20"), D("21"))


def test_cheaper_upper_bound_cannot_set_price():
    v = market_verdict(D("120"), D("110"), at("110", "20", "21"), TARGET, True)
    assert v.kind == "cheaper"
    assert not v.can_set_price


def test_squeezed_below_target():
    v = market_verdict(D("120"), D("110"), at("110", "6", "6"), TARGET, False)
    assert v.kind == "squeezed"
    assert not v.can_set_price


def test_margin_none_is_squeezed():
    v = market_verdict(D("120"), D("110"), at("110", "5", None), TARGET, False)
    assert v.kind == "squeezed"


def test_losing_at_zero_or_negative_profit():
    for profit in ("0", "-4"):
        for upper_bound in (False, True):
            v = market_verdict(D("120"), D("110"), at("110", profit, "-1"), TARGET, upper_bound)
            assert v.kind == "losing"
            assert not v.can_set_price


def test_headroom_withheld_when_breakdowns_missing():
    base = dict(listing_price=D("115"), cheapest=D("124"), at_cheapest=at("124", "30", "30"),
                target_margin_pct=TARGET, upper_bound=False)
    assert market_verdict(**base, at_listing=at("115", "21", "22")).headroom_price is None
    assert market_verdict(**base, at_headroom=at("123", "29", "29")).headroom_price is None


def test_one_sar_gap_has_no_headroom():
    v = market_verdict(D("98"), D("99"), at("99", "20", "20"), TARGET, False,
                       at_headroom=at("98", "19", "19"), at_listing=at("98", "19", "19"))
    assert v.kind == "best"
    assert v.headroom_price is None


def test_headroom_withheld_when_headroom_not_profitable_or_no_gain():
    for headroom_profit in ("0", "-2"):
        v = market_verdict(D("115"), D("124"), at("124", "30", "30"), TARGET, False,
                           at_headroom=at("123", headroom_profit, "0"),
                           at_listing=at("115", "-5", "-5"))
        assert v.headroom_price is None and v.headroom_gain is None
    # Profitable but no better than today (gain 0): not a suggestion.
    v = market_verdict(D("115"), D("124"), at("124", "30", "30"), TARGET, False,
                       at_headroom=at("123", "10", "10"), at_listing=at("115", "10", "10"))
    assert v.headroom_price is None
