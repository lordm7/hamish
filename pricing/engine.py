"""The profit engine: how much money does the seller really keep from ONE sale?

This file is plain Python on purpose: no Django, no database. You give it numbers,
it gives numbers back, which makes it easy to test and to explain.

THE FORMULA
-----------
    profit = net_revenue
             - referral_fee - fixed_fee - payment_fee - fulfilment_fee   (marketplace fees)
             - fee_vat_cost        (VAT on those fees, only if NOT VAT-registered)
             - landed_cost         (what the product cost us to get in hand)
             - own_shipping        (shipping the seller pays themselves)
             - ad_cost             (advertising per unit sold)
             - returns_cost        (expected cost of returns per unit sold)

VAT RULES (ZATCA, Saudi VAT = 15%)
----------------------------------
The shelf price the customer sees already includes 15% VAT. Whether that VAT is the
seller's money depends on whether the seller is VAT-registered with ZATCA.

* VAT-registered seller:
    - Part of the shelf price is VAT owed to ZATCA, not income:
      output_vat = price - price / 1.15, and net_revenue = q(price - output_vat).
    - VAT paid on purchases and on marketplace fees can be claimed back (input VAT),
      so fees cost only their ex-VAT amount (fee_vat_cost = 0).
    - If the seller's costs were entered VAT-inclusive, the recoverable VAT is taken
      out: landed_cost = sum(costs) / 1.15.
* Not VAT-registered seller:
    - Nothing is owed to ZATCA, so net_revenue = price and output_vat = 0.
    - VAT cannot be claimed back, so VAT charged on marketplace fees is a real cost:
      fee_vat_cost = 15% of (referral + fixed + payment + fulfilment).
    - Costs are taken as paid: landed_cost = sum(costs).

Fee amounts are stored WITHOUT VAT. Referral and payment fees are percentages of the
VAT-inclusive shelf price. Ad cost is used as given (a final cost, no VAT adjustment).
Every money line is rounded to the halala (0.01), halves up.

WHERE EACH FEE COMES FROM ("fee sources")
-----------------------------------------
Every fee component (referral, fixed, payment, fulfilment) carries a source saying how
much to trust it:
    "actual"  - read from a real order/invoice of the seller
    "seller"  - typed in by the seller (a fulfilment_fee_override, or an account override)
    "table"   - from our verified fee table
    "unknown" - we do not know it; the number shown may be too optimistic
    "none"    - the channel does not charge it (e.g. no fulfilment fee when the seller
                ships the order themselves); set by the adapter, never a warning
Priority when choosing: actual, then seller, then table, then unknown.
If a FeeRule does not say (sources=None), we infer: referral is "table" if we have a
referral/payment percentage, else "unknown"; fixed is "table". Fulfilment is always
decided here: an actual amount -> "actual"; else override -> "seller"; a matching band ->
"table"; no bands at all -> "table" (nothing to charge); bands exist but none matched
(size, weight or price range) -> "unknown".

ACTUAL AMOUNTS: a FeeRule may carry per-unit amounts read from the seller's real fee
reports (actual_referral_fee, actual_payment_fee, actual_fulfilment_fee). When one is set,
it is used as-is for that component instead of the percentage/band calculation. (The
fixed fee is already an amount, so an actual fixed fee simply goes in fixed_fee.)
Any "unknown" source (or an incomplete rule) adds the warning "fees_incomplete" once.
A missing shipping cost (own_shipping=None) adds "shipping_unknown"; a rule with
category_not_chosen adds "category_not_chosen" (a note, like category_default_used).
A rule built from the channel's default row for a requested category
(FeeRule.category_default_used) adds the note "category_default_used".
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Literal

from pricing.money import VAT_RATE, q

ZERO = Decimal("0")
ONE_PLUS_VAT = Decimal("1") + VAT_RATE  # 1.15

FeeSource = Literal["actual", "table", "seller", "unknown", "none"]
FulfilmentMethod = Literal["actual", "manual", "band", "none", "missing"]


@dataclass(frozen=True)
class CostInputs:
    """What the product cost the seller, in SAR, per unit."""

    purchase: Decimal
    inbound_shipping: Decimal
    customs: Decimal
    packaging: Decimal
    other: Decimal
    # True means the amounts above already include 15% VAT (which a registered seller recovers).
    vat_inclusive: bool


@dataclass(frozen=True)
class FulfilmentBand:
    """One row of a marketplace fulfilment price table: up to this weight and size, this fee.

    Some marketplaces charge a different fee below and above a selling price (e.g. one
    fee up to 25 SAR, another above). Such a band carries a price range, VAT-inclusive
    like the listing price: it applies when min_price < price <= max_price. So "up to
    25" is max_price=25 and "above 25" is min_price=25. None = open-ended on that side;
    a band with neither applies at every price.
    """

    max_weight_g: int
    max_longest_cm: Decimal
    fee: Decimal  # ex-VAT
    min_price: Decimal | None = None  # exclusive: the price must be ABOVE this
    max_price: Decimal | None = None  # inclusive: the price must be at most this

    def fits_price(self, price: Decimal) -> bool:
        return (self.min_price is None or price > self.min_price) and (
            self.max_price is None or price <= self.max_price
        )


@dataclass(frozen=True)
class FeeRule:
    """The marketplace fee schedule for one category. All amounts are ex-VAT."""

    referral_pct: Decimal | None  # a fraction, e.g. 0.15 for 15%; None = unknown
    min_referral_fee: Decimal
    fixed_fee: Decimal
    payment_pct: Decimal | None  # a fraction, e.g. 0.02; None = unknown
    bands: tuple[FulfilmentBand, ...]
    verified_on: date | None
    complete: bool  # False means some values are unknown
    # Optional per-component sources: keys "referral", "fixed", "payment", "fulfilment".
    sources: dict[str, FeeSource] | None = None
    # Optional per-unit amounts (ex-VAT) from the seller's real fee reports. When set, each
    # replaces the amount the table would give for that component (see module docstring).
    actual_referral_fee: Decimal | None = None
    actual_payment_fee: Decimal | None = None
    actual_fulfilment_fee: Decimal | None = None
    # True when a category was asked for but only the channel's default row (blank
    # category) applies, e.g. a category the table lists only for another fulfilment
    # method. The rate is real but may not be this category's: warns
    # "category_default_used" (a note only; it does not make the fees "unknown").
    category_default_used: bool = False
    # No category was chosen at all on a channel whose fees depend on the category
    # (Amazon.sa, noon), so the channel's default rate is used: "category_not_chosen".
    # Also a note only: the right category's rate may be higher or lower.
    category_not_chosen: bool = False


@dataclass(frozen=True)
class ListingInputs:
    """One product on one channel."""

    price: Decimal  # VAT-inclusive shelf price
    weight_g: int | None
    longest_cm: Decimal | None
    fulfilment_fee_override: Decimal | None
    # What the seller pays to ship one order themselves. None = the seller ships it but
    # has not told us the cost yet: counted as 0 with the warning "shipping_unknown",
    # so the profit is only an upper bound ("at most"). Pass ZERO when nobody pays
    # shipping (the marketplace fulfils, a physical shop, or the customer pays).
    own_shipping: Decimal | None
    ad_cost_per_unit: Decimal = ZERO
    return_rate_pct: Decimal = ZERO  # 0 to 100
    cost_per_return: Decimal = ZERO
    # Where return_rate_pct came from: "seller" (typed in) or "actual" (measured from
    # synced orders). Only a label; it never changes the numbers.
    returns_source: FeeSource = "seller"


@dataclass(frozen=True)
class Breakdown:
    """The full result: every line of the calculation, plus how far to trust it."""

    price: Decimal
    output_vat: Decimal
    net_revenue: Decimal
    referral_fee: Decimal
    fixed_fee: Decimal
    payment_fee: Decimal
    fulfilment_fee: Decimal
    fee_vat_cost: Decimal
    landed_cost: Decimal
    own_shipping: Decimal
    ad_cost: Decimal
    returns_cost: Decimal
    profit: Decimal
    margin_pct: Decimal | None  # profit as % of net revenue; None if revenue is 0
    roi_pct: Decimal | None  # profit as % of landed cost; None if cost is 0
    fulfilment_method: FulfilmentMethod
    fee_sources: dict[str, FeeSource]
    warnings: tuple[str, ...]
    verified_on: date | None


def _pick_fulfilment(listing: ListingInputs, fees: FeeRule) -> tuple[Decimal, FulfilmentMethod]:
    """Work out the fulfilment fee and how we got it."""
    if fees.actual_fulfilment_fee is not None:  # real fee reports beat everything
        return q(fees.actual_fulfilment_fee), "actual"
    if listing.fulfilment_fee_override is not None:
        return q(listing.fulfilment_fee_override), "manual"
    if not fees.bands:
        return ZERO, "none"
    if listing.weight_g is not None and listing.longest_cm is not None:
        # Cheapest band first; the first one that fits weight, longest side AND the
        # listing price wins. (target_price calls breakdown() once per candidate price,
        # so the band follows each candidate price.)
        for band in sorted(fees.bands, key=lambda b: b.fee):
            if (
                listing.weight_g <= band.max_weight_g
                and listing.longest_cm <= band.max_longest_cm
                and band.fits_price(listing.price)
            ):
                return q(band.fee), "band"
    return ZERO, "missing"


def _fee_sources(fees: FeeRule, method: FulfilmentMethod) -> dict[str, FeeSource]:
    """Decide the source of each of the four fee components (see module docstring)."""
    given = fees.sources or {}
    default_referral: FeeSource = "table" if fees.referral_pct is not None else "unknown"
    default_payment: FeeSource = "table" if fees.payment_pct is not None else "unknown"
    sources: dict[str, FeeSource] = {
        "referral": given.get("referral", default_referral),
        "fixed": given.get("fixed", "table"),
        "payment": given.get("payment", default_payment),
    }
    if method == "actual":
        sources["fulfilment"] = "actual"
    elif method == "manual":
        sources["fulfilment"] = "seller"
    elif method == "missing":
        sources["fulfilment"] = "unknown"
    else:  # "band" or "none"
        sources["fulfilment"] = given.get("fulfilment", "table")
    return sources


def landed_cost(costs: CostInputs, vat_registered: bool) -> Decimal:
    """What one unit really cost the seller, in SAR (see VAT RULES above).

    A VAT-registered seller reclaims the input VAT, so VAT-inclusive costs are divided
    by 1.15; everyone else pays costs as entered. breakdown() uses this function, and so
    does every page that shows a landed cost, so the two can never disagree.
    """
    cost_sum = (
        costs.purchase + costs.inbound_shipping + costs.customs + costs.packaging + costs.other
    )
    if vat_registered and costs.vat_inclusive:
        return q(cost_sum / ONE_PLUS_VAT)  # take out the recoverable input VAT
    return q(cost_sum)


def breakdown(
    listing: ListingInputs, costs: CostInputs, fees: FeeRule, vat_registered: bool
) -> Breakdown:
    """Calculate the profit of one sale. See the module docstring for the rules."""
    if not (ZERO <= listing.return_rate_pct <= Decimal("100")):
        raise ValueError("return_rate_pct must be between 0 and 100")

    price = listing.price

    # --- Revenue -----------------------------------------------------------
    if vat_registered:
        output_vat = q(price - price / ONE_PLUS_VAT)
    else:
        output_vat = ZERO
    net_revenue = q(price - output_vat)

    # --- Marketplace fees (ex-VAT; percentages apply to the VAT-inclusive price) ---
    if fees.actual_referral_fee is not None:
        referral_fee = q(fees.actual_referral_fee)  # from the seller's real fee reports
    elif fees.referral_pct is None:
        referral_fee = ZERO  # unknown; flagged with a warning below
    else:
        referral_fee = max(q(price * fees.referral_pct), q(fees.min_referral_fee))
    fixed_fee = q(fees.fixed_fee)
    if fees.actual_payment_fee is not None:
        payment_fee = q(fees.actual_payment_fee)
    elif fees.payment_pct is None:
        payment_fee = ZERO  # unknown; flagged with a warning below
    else:
        payment_fee = q(price * fees.payment_pct)
    fulfilment_fee, method = _pick_fulfilment(listing, fees)
    fee_total = referral_fee + fixed_fee + payment_fee + fulfilment_fee

    # A registered seller reclaims VAT on fees; an unregistered one pays it.
    fee_vat_cost = ZERO if vat_registered else q(VAT_RATE * fee_total)

    # --- Product cost ------------------------------------------------------
    landed = landed_cost(costs, vat_registered)

    # --- Ads and returns ---------------------------------------------------
    ad_cost = q(listing.ad_cost_per_unit)
    shipping_unknown = listing.own_shipping is None
    own_shipping = ZERO if shipping_unknown else q(listing.own_shipping)
    returns_cost = q(listing.return_rate_pct / Decimal("100") * listing.cost_per_return)

    profit = (
        net_revenue
        - referral_fee
        - fixed_fee
        - payment_fee
        - fulfilment_fee
        - fee_vat_cost
        - landed
        - own_shipping
        - ad_cost
        - returns_cost
    )

    margin_pct = q(profit / net_revenue * 100) if net_revenue != 0 else None
    roi_pct = q(profit / landed * 100) if landed != 0 else None

    # --- Warnings ----------------------------------------------------------
    sources = _fee_sources(fees, method)
    sources["returns"] = listing.returns_source
    warnings: list[str] = []
    if method == "missing":
        warnings.append("fulfilment_fee_missing")
    if (
        not fees.complete
        or (fees.referral_pct is None and fees.actual_referral_fee is None)
        or (fees.payment_pct is None and fees.actual_payment_fee is None)
        or any(s == "unknown" for s in sources.values())
    ):
        warnings.append("fees_incomplete")  # added once, however many reasons there are
    if fees.category_default_used:
        warnings.append("category_default_used")
    if fees.category_not_chosen:
        warnings.append("category_not_chosen")
    if shipping_unknown:
        # The seller ships it but we do not know the cost: like a missing product cost,
        # the real profit can only be lower (pricing.status treats it the same way).
        warnings.append("shipping_unknown")

    return Breakdown(
        price=price,
        output_vat=output_vat,
        net_revenue=net_revenue,
        referral_fee=referral_fee,
        fixed_fee=fixed_fee,
        payment_fee=payment_fee,
        fulfilment_fee=fulfilment_fee,
        fee_vat_cost=fee_vat_cost,
        landed_cost=landed,
        own_shipping=own_shipping,
        ad_cost=ad_cost,
        returns_cost=returns_cost,
        profit=profit,
        margin_pct=margin_pct,
        roi_pct=roi_pct,
        fulfilment_method=method,
        fee_sources=sources,
        warnings=tuple(warnings),
        verified_on=fees.verified_on,
    )


@dataclass(frozen=True)
class Target:
    """What the seller wants: a margin (% of net revenue) or a profit (SAR) per sale."""

    kind: Literal["margin_pct", "profit_sar"]
    value: Decimal


# Search range for the price, in integer halalas: 0 to 100,000 SAR.
_MAX_HALALAS = 10_000_000

# How far below the bisection answer we look for a lower price that also works.
# Why 20 halalas: every price-dependent line (net revenue, referral, payment, VAT on
# fees) is rounded to the halala, so the rounded profit is at most 4 x 0.005 = 0.02 SAR
# away from the exact profit, and a "dip" can hide prices up to ~0.04 SAR of profit
# below the answer. Exact profit rises by at least 0.20 SAR per riyal of price unless
# the fees take most of the price (a registered seller keeps 1/1.15 = 0.87 of each
# riyal before fees; with typical fees of 15-30% that is 0.57 or more). At 0.20 SAR per
# riyal, 0.04 SAR of profit is 20 halalas of price. Cheap: at most 20 extra breakdowns.
# In the rare case of fees above ~65% of the price the answer may still be a few
# halalas high, but it always meets the target (it is never too low).
_SCAN_DOWN_HALALAS = 20


def target_price(
    listing: ListingInputs,
    costs: CostInputs,
    fees: FeeRule,
    vat_registered: bool,
    target: Target,
) -> Decimal | None:
    """Smallest price (to the halala) whose breakdown meets the target, or None.

    listing.price is ignored; every candidate price is tried through breakdown(), so
    this solver can never disagree with the profit shown elsewhere.

    Returns None when even 100,000 SAR does not reach the target, and 0.00 when a free
    sale already meets it (e.g. a negative profit target).

    Why bisection (almost) works: the exact profit rises with the price (fees that grow
    with price take only a fraction of each extra riyal, and the minimum referral fee is
    a floor, not a ceiling). But profit is only ALMOST monotonic: per-line rounding can
    make it dip by a halala as the price rises (e.g. 107.83 -> 12.90 profit, 107.84 ->
    12.89, 107.85 -> 12.90). Bisection can then stop a little above the true minimum,
    so after bisection we scan a few halalas down and keep the lowest price that still
    meets the target (see _SCAN_DOWN_HALALAS).
    """
    if target.kind not in ("margin_pct", "profit_sar"):
        raise ValueError(f"unknown target kind: {target.kind!r}")
    # A margin of 100% or more would need zero costs and fees: impossible.
    if target.kind == "margin_pct" and target.value >= Decimal("100"):
        return None

    def meets(halalas: int) -> bool:
        candidate = replace(listing, price=Decimal(halalas) / 100)
        result = breakdown(candidate, costs, fees, vat_registered)
        if target.kind == "margin_pct":
            return result.margin_pct is not None and result.margin_pct >= target.value
        return result.profit >= target.value

    if not meets(_MAX_HALALAS):
        return None  # even a 100,000 SAR price does not reach it

    # Invariant: meets(high) is True. Find the smallest such value in [0, high].
    low, high = 0, _MAX_HALALAS
    while low < high:
        mid = (low + high) // 2
        if meets(mid):
            high = mid  # mid works; the answer is mid or lower
        else:
            low = mid + 1  # mid fails; the answer is higher

    # Rounding dips: a few halalas below `high` may meet the target too. Check each one
    # (never below 0) and keep the lowest that does. A failing price in between does
    # not stop the scan: after a dip, a lower price can work again.
    best = high
    for halalas in range(high - 1, max(high - _SCAN_DOWN_HALALAS, 0) - 1, -1):
        if meets(halalas):
            best = halalas
    return q(Decimal(best) / 100)
