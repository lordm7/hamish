from dataclasses import replace
from decimal import Decimal as D

import pytest

from pricing.engine import Target, breakdown, target_price
from tests.pricing.test_breakdown import C, F, L

COSTS = C(40, 5, 3, 2, 0)
FEES = F(referral_pct=D("0.15"))


def solve(target, listing=None, fees=FEES, vat=True):
    listing = listing or L(override="12")
    return target_price(listing, COSTS, fees, vat, target)


def test_target_margin_20_worked_example():
    assert solve(Target("margin_pct", D("20"))) == D("113.62")


def test_one_halala_less_misses_target():
    listing = L(override="12")
    price = solve(Target("margin_pct", D("20")))
    at = breakdown(replace(listing, price=price), COSTS, FEES, True)
    below = breakdown(replace(listing, price=price - D("0.01")), COSTS, FEES, True)
    assert at.margin_pct >= D("20")
    assert below.margin_pct < D("20")


def test_target_profit_sar_roundtrip():
    listing = L(override="12")
    price = solve(Target("profit_sar", D("25")))
    assert breakdown(replace(listing, price=price), COSTS, FEES, True).profit >= D("25")
    assert breakdown(replace(listing, price=price - D("0.01")), COSTS, FEES, True).profit < D("25")


def test_unreachable_margin_returns_none():
    assert solve(Target("margin_pct", D("100"))) is None


def test_unreachable_when_fees_exceed_revenue():
    assert solve(Target("margin_pct", D("1")), fees=F(referral_pct=D("0.95"))) is None


def test_target_with_ads_and_returns():
    listing = L(override="12", ads="5", return_rate="8", cost_per_return="25")
    assert solve(Target("margin_pct", D("20")), listing=listing) == D("126.45")


def test_unknown_kind_raises():
    with pytest.raises(ValueError):
        solve(Target("roi_pct", D("20")))  # type: ignore[arg-type]


# --- Final review: profit can dip by a halala, so the answer is scanned downward -----


def test_target_price_is_the_true_minimum_despite_rounding_dips():
    """Registered, referral 15%, payment 2.5%, fulfilment 12, cost 50, profit >= 12.90.

    Per-line rounding makes profit wobble: 107.83 -> 12.90, 107.84 -> 12.89 (a dip),
    107.85 -> 12.90. Plain bisection lands on 107.85; the true minimum is 107.83.
    """
    fees = F(referral_pct=D("0.15"), payment="0.025")
    listing = L(override="12")
    target = Target("profit_sar", D("12.90"))
    assert breakdown(replace(listing, price=D("107.84")), COSTS, fees, True).profit == D("12.89")
    assert solve(target, fees=fees) == D("107.83")
    # And nothing below it reaches the target.
    for halalas in range(10773, 10783):
        price = D(halalas) / 100
        assert breakdown(replace(listing, price=price), COSTS, fees, True).profit < D("12.90")


def test_target_already_met_at_price_zero_returns_zero():
    """A (negative) profit target that even a free sale meets: the answer is 0.00."""
    # At price 0: profit = -12 fulfilment - 50 cost = -62, which is >= -100.
    assert solve(Target("profit_sar", D("-100"))) == D("0.00")


def test_unreachable_profit_target_returns_none():
    assert solve(Target("profit_sar", D("10")), fees=F(referral_pct=D("0.95"))) is None


def test_target_price_crosses_price_split():
    """EXAMPLE band values (not real fees). A band that costs more above 25 SAR means the
    solver must use the band of each candidate price, and the result must meet the target."""
    from tests.pricing.test_breakdown import EXAMPLE_SPLIT_BANDS

    fees = F(referral_pct=D("0.15"), bands=EXAMPLE_SPLIT_BANDS)
    costs = C(10, 0, 0, 0, 0)
    listing = L(price="1", weight=300, longest="20")
    # Profit target 5 SAR: needs a price above 25, so the dearer (7) band applies.
    price = target_price(listing, costs, fees, True, Target("profit_sar", D("5")))
    assert price > D("25")
    at = breakdown(replace(listing, price=price), costs, fees, True)
    assert at.fulfilment_fee == D("7") and at.profit >= D("5")
    below = breakdown(replace(listing, price=price - D("0.01")), costs, fees, True)
    assert below.profit < D("5")
    # Profit target 1 SAR is met below the split, with the cheaper (5) band.
    low = target_price(listing, costs, fees, True, Target("profit_sar", D("1")))
    assert low <= D("25")
    assert breakdown(replace(listing, price=low), costs, fees, True).fulfilment_fee == D("5")
