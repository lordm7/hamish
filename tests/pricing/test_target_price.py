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
