"""The status of a profit result: loss, thin, nocost, unknown or ok.

Plain Python like the engine (no Django), so the domain code (catalog.services, the
dashboard) and the presentation code (web.breakdown, the profit cards) both use this
one function and can never disagree.
"""

from decimal import Decimal

from pricing.engine import Breakdown


def is_upper_bound(result: Breakdown, has_cost=True) -> bool:
    """True when the profit is only an upper bound ("at most"): something is missing.

    Unknown fees, no product cost, or a shipping cost the seller has not entered can
    only lower the real profit. Every page (cards, dashboard, charts, market verdicts)
    asks this one function, so they always agree.
    """
    return (
        not has_cost
        or "fees_incomplete" in result.warnings
        or "shipping_unknown" in result.warnings
    )


def profit_status(result: Breakdown, thin_margin_pct: Decimal, has_cost=True) -> str:
    """The badge for a breakdown: loss, thin, nocost, unknown or ok (checked in that order).

    A missing cost or unknown fees can only make the profit lower, so a loss or a thin
    margin is still true; only an "ok" result becomes "nocost" (no product cost, or no
    shipping cost for an order the seller ships, entered) or "unknown" (some fees
    missing), because we cannot call it profitable.
    A margin of None (no revenue at all) counts as thin.
    """
    if result.profit < 0:
        return "loss"
    if result.margin_pct is None or result.margin_pct < thin_margin_pct:
        return "thin"
    if not has_cost or "shipping_unknown" in result.warnings:
        return "nocost"
    if "fees_incomplete" in result.warnings:
        return "unknown"
    return "ok"
