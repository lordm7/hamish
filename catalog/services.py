"""Turn database rows into inputs for the pure profit engine (pricing/engine.py).

The engine knows nothing about Django. This module is the adapter in between:

    resolve_fees()        which fees apply? -> engine FeeRule (+ the FeeSchedule used)
    to_cost_inputs()      ProductCost (any currency) -> engine CostInputs in SAR
    listing_breakdown()   a Listing -> the engine's full Breakdown
    listing_target_price() a Listing + a target -> the price that reaches it

WHERE EACH FEE COMES FROM (per component: referral, fixed, payment, fulfilment)
------------------------------------------------------------------------------
For each component we take the first of these that has a value:
    1. "actual"  the seller's own real fees (latest ActualFeeSummary with a value)
    2. "seller"  the seller's AccountFeeOverride (or, for fulfilment only, the
                 listing's fulfilment_fee_override, which the engine labels itself)
    3. "table"   our verified FeeSchedule
    4. "unknown" nobody knows it; the engine then warns "fees_incomplete"

How actual fees reach the engine: an ActualFeeSummary stores SAR per unit, not a
percentage. So for referral, payment and fulfilment we hand the engine the amount
itself (FeeRule.actual_referral_fee / actual_payment_fee / actual_fulfilment_fee) and
the engine uses it instead of calculating from the table. The fixed fee is already an
amount, so an actual fixed fee simply becomes FeeRule.fixed_fee.

Tenant safety: only AccountFeeOverride and ActualFeeSummary are seller-owned, and we
read them ONLY with `.for_account(account)`. With account=None (the public calculator)
we skip them completely, so no seller data is ever used.
"""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from pricing.engine import (
    Breakdown,
    CostInputs,
    FeeRule,
    FulfilmentBand,
    ListingInputs,
    Target,
    breakdown,
    target_price,
)
from pricing.money import q

from .models import AccountFeeOverride, ActualFeeSummary, FeeSchedule, Listing, ProductCost

ZERO = Decimal("0")


def _find_schedule(channel, category_code, fulfilment_method, on):
    """The FeeSchedule that applies on date `on`, or None.

    Candidates: this channel, already in effect (effective_from <= on), whose category is
    ours or blank (channel default) and whose fulfilment method is ours or blank (any).
    Best candidate: our exact category first, then our exact fulfilment method, then
    the newest effective_from (then the newest id, so the result is always the same).
    """
    candidates = FeeSchedule.objects.filter(
        channel=channel,
        effective_from__lte=on,
        category_code__in={category_code, ""},
        fulfilment_method__in={fulfilment_method, ""},
    )

    def rank(schedule):
        exact_category = category_code != "" and schedule.category_code == category_code
        exact_method = fulfilment_method != "" and schedule.fulfilment_method == fulfilment_method
        return (exact_category, exact_method, schedule.effective_from, schedule.id)

    return max(candidates, key=rank, default=None)


def _find_override(account, channel, category_code):
    """The seller's override for this category, else their channel-wide one, else None."""
    overrides = AccountFeeOverride.objects.for_account(account).filter(
        channel=channel, category_code__in={category_code, ""}
    )
    # Sort so the category-specific row (non-blank category_code) comes first.
    return max(overrides, key=lambda o: o.category_code != "", default=None)


def _latest_actuals(account, product, channel):
    """Per component, the newest actual per-unit amount, e.g. {"referral": Decimal("9.50")}.

    "Newest" is per component: if the latest summary has no payment value, the payment
    value comes from the newest summary that does have one.
    """
    summaries = (
        ActualFeeSummary.objects.for_account(account)
        .filter(product=product, channel=channel)
        .order_by("-period_end", "-id")
    )
    fields = {
        "referral": "referral_per_unit",
        "fixed": "fixed_per_unit",
        "payment": "payment_per_unit",
        "fulfilment": "fulfilment_per_unit",
    }
    actuals = {}
    for summary in summaries:  # newest first
        for component, field in fields.items():
            value = getattr(summary, field)
            if component not in actuals and value is not None:
                actuals[component] = value
    return actuals


def resolve_fees(
    account, channel, category_code, fulfilment_method, on: date, product=None
) -> tuple[FeeRule, FeeSchedule | None]:
    """Build the engine FeeRule for one channel/category/fulfilment method on a date.

    `account` may be None (public calculator): then no overrides and no actuals.
    `product` is only needed for actual fees. Returns (rule, schedule used or None).
    """
    # --- Step 1: the table (or nothing) -------------------------------------------------
    schedule = _find_schedule(channel, category_code or "", fulfilment_method or "", on)
    if schedule is not None:
        referral_pct = schedule.referral_pct
        min_referral_fee = schedule.min_referral_fee
        fixed_fee = schedule.fixed_fee
        payment_pct = schedule.payment_pct
        bands = tuple(
            FulfilmentBand(b.max_weight_g, b.max_longest_cm, b.fee) for b in schedule.bands.all()
        )
        sources = {
            "referral": "table" if referral_pct is not None else "unknown",
            "fixed": "table",
            "payment": "table",
            "fulfilment": "table",
        }
    else:
        referral_pct, min_referral_fee, fixed_fee, payment_pct, bands = None, ZERO, ZERO, ZERO, ()
        sources = dict.fromkeys(("referral", "fixed", "payment", "fulfilment"), "unknown")

    # --- Step 2: the seller's override replaces non-null fields ------------------------
    actuals = {}
    if account is not None:
        override = _find_override(account, channel, category_code or "")
        if override is not None:
            if override.referral_pct is not None:
                referral_pct = override.referral_pct
                sources["referral"] = "seller"
            if override.fixed_fee is not None:
                fixed_fee = override.fixed_fee
                sources["fixed"] = "seller"
            if override.payment_pct is not None:
                payment_pct = override.payment_pct
                sources["payment"] = "seller"

        # --- Step 3: the seller's real fees beat everything ----------------------------
        if product is not None:
            actuals = _latest_actuals(account, product, channel)
            for component in actuals:
                sources[component] = "actual"
            if "fixed" in actuals:
                fixed_fee = actuals["fixed"]  # the fixed fee is an amount already

    rule = FeeRule(
        referral_pct=referral_pct,
        min_referral_fee=min_referral_fee,
        fixed_fee=fixed_fee,
        payment_pct=payment_pct,
        bands=bands,
        verified_on=schedule.verified_on if schedule else None,
        # Without a verified table we cannot call the fees complete.
        complete=schedule.complete if schedule else False,
        sources=sources,
        actual_referral_fee=actuals.get("referral"),
        actual_payment_fee=actuals.get("payment"),
        actual_fulfilment_fee=actuals.get("fulfilment"),
    )
    return rule, schedule


def to_cost_inputs(cost: ProductCost | None) -> CostInputs:
    """Convert a ProductCost to SAR for the engine. No cost recorded -> all zeros."""
    if cost is None:
        return CostInputs(ZERO, ZERO, ZERO, ZERO, ZERO, vat_inclusive=False)
    rate = cost.fx_rate_to_sar  # e.g. 3.75 for USD; 1 for SAR
    return CostInputs(
        purchase=q(cost.purchase * rate),
        inbound_shipping=q(cost.inbound_shipping * rate),
        customs=q(cost.customs * rate),
        packaging=q(cost.packaging * rate),
        other=q(cost.other * rate),
        vat_inclusive=cost.vat_inclusive,
    )


def _engine_inputs(listing: Listing, on: date):
    """Everything the engine needs for one listing: (listing inputs, costs, fees, vat flag)."""
    product = listing.product
    account = listing.account
    # A listing may set its own category; blank means "use the product's category".
    category_code = listing.category_code or product.category_code
    fees, _schedule = resolve_fees(
        account, listing.channel, category_code, listing.fulfilment_method, on, product=product
    )
    inputs = ListingInputs(
        price=listing.price,
        weight_g=product.weight_g,
        longest_cm=product.longest_cm,
        fulfilment_fee_override=listing.fulfilment_fee_override,  # engine labels it "seller"
        own_shipping=listing.own_shipping,
        ad_cost_per_unit=product.ad_cost_per_unit,
        return_rate_pct=product.return_rate_pct,
        cost_per_return=product.cost_per_return,
    )
    costs = to_cost_inputs(product.current_cost)
    return inputs, costs, fees, account.vat_registered


def listing_breakdown(listing: Listing, on: date | None = None) -> Breakdown:
    """The profit of one sale of this listing, using the fees in effect on `on` (default today)."""
    inputs, costs, fees, vat_registered = _engine_inputs(listing, on or timezone.localdate())
    return breakdown(inputs, costs, fees, vat_registered)


def listing_target_price(listing: Listing, target: Target) -> Decimal | None:
    """The lowest price that reaches `target` with today's fees, or None if none does."""
    inputs, costs, fees, vat_registered = _engine_inputs(listing, timezone.localdate())
    # target_price tries many prices itself; the listing's current price is ignored.
    return target_price(inputs, costs, fees, vat_registered, target)
