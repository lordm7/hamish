"""The market verdict: how a listing's price compares with the cheapest competitor.

Plain Python like the engine (no Django). The caller works out the profit at the
relevant prices (with the engine) and passes the results in; this module only decides.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pricing.engine import Breakdown

# best = we are the cheapest (or tied); cheaper = a competitor is cheaper but we still
# meet the target margin at their price; squeezed = at their price the margin is below
# target; losing = at their price we would make no profit; nodata = no fresh confirmed offer.
VerdictKind = Literal["best", "cheaper", "squeezed", "losing", "nodata"]

# The kinds that raise an alert (a competitor is cheaper than the listing).
ALERT_KINDS = ("cheaper", "squeezed", "losing")


@dataclass(frozen=True)
class Verdict:
    kind: VerdictKind
    competitor_price: Decimal | None  # the cheapest fresh confirmed price
    profit: Decimal | None  # profit per sale at the relevant price
    margin_pct: Decimal | None
    headroom_price: Decimal | None  # "best" only: a higher price that is still the cheapest
    headroom_gain: Decimal | None  # extra profit per sale at the headroom price
    upper_bound: bool  # fees unknown or cost missing: profit is "at most"
    can_set_price: bool  # matching the competitor is a safe one-click action


def market_verdict(
    listing_price: Decimal,
    cheapest: Decimal | None,
    at_cheapest: Breakdown | None,
    target_margin_pct: Decimal,
    upper_bound: bool,
    at_headroom: Breakdown | None = None,
    at_listing: Breakdown | None = None,
) -> Verdict:
    """Decide the verdict from the prices and the profit at the cheapest competitor price."""
    if cheapest is None:
        return Verdict("nodata", None, None, None, None, None, upper_bound, False)

    if listing_price <= cheapest:
        headroom_price = None
        headroom_gain = None
        # Room to raise the price and still be the cheapest (1 SAR under the competitor).
        candidate = cheapest - 1
        # Only suggest it when it is provable (known fees and cost), profitable and
        # actually earns more than today; never a loss-making or unprovable price.
        if (candidate > listing_price and not upper_bound
                and at_headroom is not None and at_listing is not None
                and at_headroom.profit > 0):
            gain = at_headroom.profit - at_listing.profit
            if gain > 0:
                headroom_price = candidate
                headroom_gain = gain
        return Verdict(
            "best", cheapest,
            at_listing.profit if at_listing else None,
            at_listing.margin_pct if at_listing else None,
            headroom_price, headroom_gain, upper_bound, False,
        )

    # A competitor is cheaper: what would matching them do to our profit?
    profit, margin = at_cheapest.profit, at_cheapest.margin_pct
    if profit <= 0:
        kind = "losing"
    elif margin is None or margin < target_margin_pct:
        kind = "squeezed"
    else:
        kind = "cheaper"
    return Verdict(kind, cheapest, profit, margin, None, None, upper_bound,
                   can_set_price=(kind == "cheaper" and not upper_bound))
