"""pricing.status.profit_status: one status rule for the dashboard and the cards."""

from decimal import Decimal as D

import pytest

from pricing.engine import CostInputs, FeeRule, ListingInputs, breakdown
from pricing.status import profit_status

THIN = D("10")


def result(price="100", cost="0", complete=True):
    """A breakdown with a 10% referral fee, no VAT registration, one cost amount."""
    listing = ListingInputs(price=D(price), weight_g=None, longest_cm=None,
                            fulfilment_fee_override=D("0"), own_shipping=D("0"),
                            ad_cost_per_unit=D("0"), return_rate_pct=D("0"),
                            cost_per_return=D("0"))
    costs = CostInputs(D(cost), D("0"), D("0"), D("0"), D("0"), vat_inclusive=False)
    fees = FeeRule(referral_pct=D("0.10") if complete else None, min_referral_fee=D("0"),
                   fixed_fee=D("0"), payment_pct=D("0"), bands=(), verified_on=None,
                   complete=complete)
    return breakdown(listing, costs, fees, False)


@pytest.mark.parametrize(("res", "has_cost", "expected"), [
    # Profit = 100 - 11.50 (fee + VAT on it) - cost.
    (dict(cost="20"), True, "ok"),            # 68.50%
    (dict(cost="80"), True, "thin"),          # 8.50% < 10%
    (dict(cost="95"), True, "loss"),          # -6.50
    (dict(cost="0"), False, "nocost"),        # no cost entered, else fine
    (dict(cost="20", complete=False), True, "unknown"),  # fees unknown, else fine
    # Precedence: a loss or a thin margin stays true whatever is missing.
    # (With unknown fees nothing is deducted for them: profit = 100 - cost.)
    (dict(cost="110", complete=False), False, "loss"),
    (dict(cost="80"), False, "thin"),
    (dict(cost="92", complete=False), True, "thin"),
    # Missing cost is reported before unknown fees.
    (dict(cost="0", complete=False), False, "nocost"),
    # No revenue: margin None counts as thin.
    (dict(price="0"), True, "thin"),
])
def test_profit_status_precedence(res, has_cost, expected):
    assert profit_status(result(**res), THIN, has_cost) == expected


def test_unknown_shipping_is_cost_missing_and_an_upper_bound():
    from pricing.status import is_upper_bound

    listing = ListingInputs(price=D("100"), weight_g=None, longest_cm=None,
                            fulfilment_fee_override=D("0"), own_shipping=None)
    costs = CostInputs(D("20"), D("0"), D("0"), D("0"), D("0"), vat_inclusive=False)
    fees = FeeRule(referral_pct=D("0.10"), min_referral_fee=D("0"), fixed_fee=D("0"),
                   payment_pct=D("0"), bands=(), verified_on=None, complete=True)
    res = breakdown(listing, costs, fees, False)
    assert profit_status(res, THIN, True) == "nocost"  # never a green "Profitable"
    assert is_upper_bound(res, True) is True


def test_is_upper_bound_for_known_results():
    from pricing.status import is_upper_bound

    assert is_upper_bound(result(cost="20"), True) is False
    assert is_upper_bound(result(cost="20"), False) is True  # no product cost
    assert is_upper_bound(result(cost="20", complete=False), True) is True  # unknown fees
