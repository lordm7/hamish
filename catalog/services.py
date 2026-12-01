"""Turn database rows into inputs for the pure profit engine (pricing/engine.py).

The engine knows nothing about Django. This module is the adapter in between:

    resolve_fees()        which fees apply? -> engine FeeRule (+ the FeeSchedule used)
    to_cost_inputs()      ProductCost (any currency) -> engine CostInputs in SAR
                          (via cost_inputs_in_sar(), shared with the public calculator)
    listing_breakdown()   a Listing -> the engine's full Breakdown
    listing_target_price() a Listing + a target -> the price that reaches it
    dashboard_rows()      every listing of a seller with its breakdown and status
    dashboard_summary()   the dashboard's tiles (counts and the average margin)

WHERE EACH FEE COMES FROM (per component: referral, fixed, payment, fulfilment)
------------------------------------------------------------------------------
For each component we take the first of these that has a value:
    1. "actual"  the seller's own real fees (latest ActualFeeSummary with a value)
    2. "seller"  the seller's AccountFeeOverride, per field: their rate for this
                 category, else their "All categories" rate for the channel (or, for
                 fulfilment only, the listing's fulfilment_fee_override, which the
                 engine labels itself)
    3. "table"   our verified FeeSchedule
    4. "unknown" nobody knows it; the engine then warns "fees_incomplete"
A component the channel does not charge at all gets "none" instead of "table": the
fulfilment fee when the seller ships it themselves, and every fee of a physical shop.

How actual fees reach the engine: an ActualFeeSummary stores SAR per unit, not a
percentage. So for referral, payment and fulfilment we hand the engine the amount
itself (FeeRule.actual_referral_fee / actual_payment_fee / actual_fulfilment_fee) and
the engine uses it instead of calculating from the table. The fixed fee is already an
amount, so an actual fixed fee simply becomes FeeRule.fixed_fee.

Tenant safety: only AccountFeeOverride and ActualFeeSummary are seller-owned, and we
read them ONLY with `.for_account(account)`. With account=None (the public calculator)
we skip them completely, so no seller data is ever used.
"""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from django.db import transaction
from django.db.models import Prefetch
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils import timezone

from integrations.services import ORDER_CHANNELS, SalesSummary, actual_return_rate, sales_summary
from pricing.engine import (
    Breakdown,
    CostInputs,
    FeeRule,
    FulfilmentBand,
    ListingInputs,
    Target,
    breakdown,
    landed_cost,
    target_price,
)
from pricing.money import q
from pricing.status import is_upper_bound, profit_status

from .models import (
    AccountFeeOverride,
    ActualFeeSummary,
    Channel,
    FeeSchedule,
    Listing,
    Product,
    ProductCost,
)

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


def _find_band_schedule(channel, category_code, fulfilment_method, on):
    """The FeeSchedule whose fulfilment size bands apply, or None.

    Bands are looked up on their own, because marketplaces publish them separately from
    referral fees: e.g. Amazon has one referral row per category (method blank) and ONE
    channel-wide "fba" row with the size bands. Only schedules that HAVE bands count.
    Best first: our method + our category, our method + default category, then rows
    with a blank method ("any"): our category, then default. Within a tier: newest.
    """
    candidates = FeeSchedule.objects.filter(
        channel=channel,
        effective_from__lte=on,
        category_code__in={category_code, ""},
        fulfilment_method__in={fulfilment_method, ""},
        bands__isnull=False,
    ).distinct()

    def rank(schedule):
        exact_method = fulfilment_method != "" and schedule.fulfilment_method == fulfilment_method
        exact_category = category_code != "" and schedule.category_code == category_code
        return (exact_method, exact_category, schedule.effective_from, schedule.id)

    return max(candidates, key=rank, default=None)


# Override fields per fee component (AccountFeeOverride has no fulfilment field).
OVERRIDE_FIELDS = {"referral": "referral_pct", "payment": "payment_pct", "fixed": "fixed_fee"}


def _override_values(account, channel, category_code):
    """The seller's own rates that apply, per component: {"payment": Decimal(...)}.

    Each field falls back on its own: the seller's rate for this category, else their
    "All categories" rate for the channel, else nothing (the fee table then decides).
    So a kitchen-only referral rate keeps the seller's channel-wide payment rate.
    """
    overrides = AccountFeeOverride.objects.for_account(account).filter(
        channel=channel, category_code__in={category_code, ""}
    )
    # The category row first, then the channel-wide row (blank category_code).
    ordered = sorted(overrides, key=lambda o: o.category_code == "")
    values = {}
    for component, field in OVERRIDE_FIELDS.items():
        for override in ordered:
            value = getattr(override, field)
            if value is not None:
                values[component] = value
                break
    return values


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


def _category_default_used(channel, category_code, schedule):
    """True when a category was asked for but the channel default row had to be used.

    Only for channels whose fee tables name categories at all (Amazon.sa, noon). Salla,
    Zid, Shopify and shops have one rate for everything, so a product's category is not
    "missing" there. The exists() query runs only when the default row was used.
    """
    if not category_code or schedule is None or schedule.category_code != "":
        return False
    return channel_has_categories(channel)


# Ids of the channels whose fee tables name categories (Amazon.sa, noon), loaded once and
# kept until a FeeSchedule is saved or deleted (see forget_category_channels below). It
# saves one query per listing on the dashboard and product page.
_category_channel_ids = None


def channel_has_categories(channel) -> bool:
    """True when this channel's fees depend on the product category."""
    global _category_channel_ids
    if _category_channel_ids is None:
        _category_channel_ids = set(
            FeeSchedule.objects.exclude(category_code="").values_list("channel_id", flat=True)
        )
    return channel.pk in _category_channel_ids


@receiver([post_save, post_delete], sender=FeeSchedule)
def forget_category_channels(**kwargs):
    """A fee row changed (load_fees, the admin, a test): load the channel list again."""
    global _category_channel_ids
    _category_channel_ids = None


def _category_not_chosen(channel, category_code, schedule):
    """True when NO category was chosen on a channel whose fees depend on the category.

    Same channels as _category_default_used (Amazon.sa, noon: their fee tables name
    categories). The default rate is used then, and the card asks the seller to pick
    the category, because the right category's rate may be higher or lower.
    """
    if category_code or schedule is None:
        return False
    return channel_has_categories(channel)


def seller_ships(listing) -> bool:
    """True when the seller sends the order themselves, so shipping costs them money.

    Self-ship (no fulfilment method) on any channel except a physical shop, where the
    customer takes the product home. With FBA/FBN/FBP the marketplace ships it.
    """
    return listing.fulfilment_method == "" and listing.channel.kind != "physical"


def shipping_for_engine(listing):
    """The engine's own_shipping: the seller's number, or None when it is unknown.

    Listing.own_shipping is None until the seller enters it ("0" is a real answer:
    e.g. the customer pays shipping). Unknown matters only when the seller ships the
    order; otherwise nobody pays it, so it is 0.
    """
    if listing.own_shipping is not None:
        return listing.own_shipping
    return None if seller_ships(listing) else ZERO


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
        sources = {
            "referral": "table" if referral_pct is not None else "unknown",
            "fixed": "table",
            "payment": "table" if payment_pct is not None else "unknown",
            "fulfilment": "table",
        }
    else:
        referral_pct, min_referral_fee, fixed_fee, payment_pct = None, ZERO, ZERO, ZERO
        sources = dict.fromkeys(("referral", "fixed", "payment", "fulfilment"), "unknown")

    # --- Step 1b: fulfilment bands, found separately (see _find_band_schedule) ----------
    band_schedule = _find_band_schedule(channel, category_code or "", fulfilment_method or "", on)
    if band_schedule is not None:
        bands = tuple(
            FulfilmentBand(b.max_weight_g, b.max_longest_cm, b.fee, b.min_price, b.max_price)
            for b in band_schedule.bands.all()
        )
        sources["fulfilment"] = "table"
    else:
        bands = ()
        if fulfilment_method:
            # A method such as "fba" was asked for but no table has its fees: never a
            # silent 0. "unknown" makes the engine warn "fees_incomplete".
            sources["fulfilment"] = "unknown"
        elif schedule is not None:
            # Self-ship (no method), the channel's fees are known, and it has no size
            # bands: the marketplace charges no fulfilment fee at all. That 0 is not a
            # number read from a fee table, so it gets its own honest source "none"
            # (not "table", and not "unknown": it is no reason to warn). Without any
            # schedule we know nothing about the channel, so it stays "unknown".
            sources["fulfilment"] = "none"

    # --- Step 1c: declared gaps are unknown, never a silent table value -------------
    # e.g. zid's "+ 1 SAR" per transaction: fixed_fee is stored as 0 (the column cannot
    # be null), but the table declares it a gap, so it counts as unknown.
    gaps = set(schedule.gaps) if schedule is not None else set()
    for component in gaps:
        sources[component] = "unknown"

    # --- Step 1d: a physical shop has no platform, so nothing is charged ---------------
    # Its fee row holds zeros because there is no marketplace taking a cut, not because
    # a fee table says "0". Like self-ship fulfilment, those zeros get the source "none"
    # ("Not charged"), never "table" (a verified-looking number). A seller who pays a
    # card-terminal fee can still enter it as their own rate (Step 2 marks it "seller").
    if channel.kind == "physical" and schedule is not None:
        for component in ("referral", "fixed", "payment", "fulfilment"):
            if sources[component] == "table":
                sources[component] = "none"

    # --- Step 2: the seller's own rates replace the table, field by field -------------
    actuals = {}
    if account is not None:
        seller = _override_values(account, channel, category_code or "")
        if "referral" in seller:
            referral_pct = seller["referral"]
        if "fixed" in seller:
            fixed_fee = seller["fixed"]
        if "payment" in seller:
            payment_pct = seller["payment"]
        for component in seller:
            sources[component] = "seller"

        # --- Step 3: the seller's real fees beat everything ----------------------------
        if product is not None:
            actuals = _latest_actuals(account, product, channel)
            for component in actuals:
                sources[component] = "actual"
            if "fixed" in actuals:
                fixed_fee = actuals["fixed"]  # the fixed fee is an amount already

    # --- Step 4: complete? ---------------------------------------------------------------
    # Without a verified table we cannot call the fees complete. An incomplete table
    # becomes complete only through its DECLARED gaps (FeeSchedule.gaps, from the fee
    # JSON): once the seller's rates or real fees cover every gap. An incomplete table
    # with no gaps (e.g. noon's "some exceptions apply" rows) never becomes complete.
    complete = False
    if schedule is not None:
        covered = all(sources[component] in ("seller", "actual") for component in gaps)
        complete = schedule.complete or (bool(gaps) and covered)

    rule = FeeRule(
        referral_pct=referral_pct,
        min_referral_fee=min_referral_fee,
        fixed_fee=fixed_fee,
        payment_pct=payment_pct,
        bands=bands,
        verified_on=schedule.verified_on if schedule else None,
        complete=complete,
        sources=sources,
        actual_referral_fee=actuals.get("referral"),
        actual_payment_fee=actuals.get("payment"),
        actual_fulfilment_fee=actuals.get("fulfilment"),
        # A category was asked for, but the best row is the channel default (blank
        # category): e.g. noon lists "laptops" only for FBN/FBP, so a self-ship listing
        # gets noon's default rate. We keep that rate (it is the channel's own rule for
        # "other" categories) but say so, instead of passing it off as the category's.
        category_default_used=_category_default_used(channel, category_code, schedule),
        category_not_chosen=_category_not_chosen(channel, category_code, schedule),
    )
    return rule, schedule


def cost_inputs_in_sar(purchase, inbound_shipping, customs, packaging, other,
                      fx_rate, vat_inclusive) -> CostInputs:
    """Engine CostInputs from cost parts in any currency: each part x fx_rate, rounded.

    fx_rate is riyals per unit of the currency (3.75 for USD, 1 for SAR). Shared by
    saved costs (to_cost_inputs) and the public calculator, so both convert the same way.
    """
    return CostInputs(
        purchase=q(purchase * fx_rate),
        inbound_shipping=q(inbound_shipping * fx_rate),
        customs=q(customs * fx_rate),
        packaging=q(packaging * fx_rate),
        other=q(other * fx_rate),
        vat_inclusive=vat_inclusive,
    )


def to_cost_inputs(cost: ProductCost | None) -> CostInputs:
    """Convert a ProductCost to SAR for the engine. No cost recorded -> all zeros."""
    if cost is None:
        return CostInputs(ZERO, ZERO, ZERO, ZERO, ZERO, vat_inclusive=False)
    return cost_inputs_in_sar(
        cost.purchase, cost.inbound_shipping, cost.customs, cost.packaging, cost.other,
        fx_rate=cost.fx_rate_to_sar, vat_inclusive=cost.vat_inclusive,
    )


def landed_cost_sar(cost: ProductCost | None, vat_registered: bool) -> Decimal | None:
    """The landed cost of one unit in SAR, exactly as the profit engine counts it.

    Same path as a breakdown: to_cost_inputs() converts to SAR, then the engine's own
    landed_cost() applies the VAT rule (a VAT-registered seller reclaims the VAT in
    VAT-inclusive costs). Pages showing a landed cost use this, so they always agree
    with the breakdown. None when there is no cost.
    """
    if cost is None:
        return None
    return landed_cost(to_cost_inputs(cost), vat_registered)


def _resolve_listing_fees(listing: Listing, on: date, with_actuals=True) -> FeeRule:
    """resolve_fees() for a listing. with_actuals=False leaves out the seller's real fees."""
    product = listing.product
    # A listing may set its own category; blank means "use the product's category".
    category_code = listing.category_code or product.category_code
    fees, _schedule = resolve_fees(
        listing.account,
        listing.channel,
        category_code,
        listing.fulfilment_method,
        on,
        product=product if with_actuals else None,
    )
    return fees


def _engine_inputs(listing: Listing, on: date):
    """Everything the engine needs for one listing: (listing inputs, costs, fees, vat flag)."""
    product = listing.product
    fees = _resolve_listing_fees(listing, on)
    # A measured return rate (enough synced orders) beats the seller's own guess.
    actual_rate = actual_return_rate(listing.account, product, listing.channel, on)
    inputs = ListingInputs(
        price=listing.price,
        weight_g=product.weight_g,
        longest_cm=product.longest_cm,
        fulfilment_fee_override=listing.fulfilment_fee_override,  # engine labels it "seller"
        own_shipping=shipping_for_engine(listing),  # None = the seller ships, cost unknown
        ad_cost_per_unit=product.ad_cost_per_unit,
        return_rate_pct=product.return_rate_pct if actual_rate is None else actual_rate,
        cost_per_return=product.cost_per_return,
        returns_source="seller" if actual_rate is None else "actual",
    )
    # The cost in effect on that date (a future-dated cost must not count yet).
    costs = to_cost_inputs(product.cost_on(on))
    return inputs, costs, fees, listing.account.vat_registered


def listing_breakdown(listing: Listing, on: date | None = None) -> Breakdown:
    """The profit of one sale of this listing, using the fees in effect on `on` (default today)."""
    inputs, costs, fees, vat_registered = _engine_inputs(listing, on or timezone.localdate())
    return breakdown(inputs, costs, fees, vat_registered)


def _actuals_as_rates(fees: FeeRule, listing: Listing, on: date) -> FeeRule:
    """For the target-price search and listing_breakdown_at: turn actual referral/payment
    amounts into rates.

    An actual referral of 14.85 SAR seen at a 99.00 price is really 15% of the price. If
    we kept 14.85 fixed, every candidate price would pay the same fee and the suggested
    price would be wrong. So the search uses rate = actual / listing.price, which grows
    with each candidate price. The source stays "actual".
    If the listing price is 0 we cannot work out a rate: that actual is ignored and the
    component falls back to the next source (seller -> table -> unknown).
    Actual fixed and fulfilment fees do not depend on the price, so they stay amounts.
    """
    price = listing.price
    sources = dict(fees.sources or {})
    changes = {}
    fallback = None  # the same fees without actuals; only fetched if needed
    components = [
        ("referral", "actual_referral_fee", "referral_pct"),
        ("payment", "actual_payment_fee", "payment_pct"),
    ]
    for component, actual_field, rate_field in components:
        actual = getattr(fees, actual_field)
        if actual is None:
            continue
        changes[actual_field] = None  # the engine must use the rate, not the fixed amount
        if price > 0:
            changes[rate_field] = actual / price
        else:
            if fallback is None:
                fallback = _resolve_listing_fees(listing, on, with_actuals=False)
            changes[rate_field] = getattr(fallback, rate_field)
            sources[component] = fallback.sources[component]
    return replace(fees, sources=sources, **changes)


def listing_target_price(listing: Listing, target: Target) -> Decimal | None:
    """The lowest price that reaches `target` with today's fees, or None if none does."""
    on = timezone.localdate()
    inputs, costs, fees, vat_registered = _engine_inputs(listing, on)
    fees = _actuals_as_rates(fees, listing, on)
    # target_price tries many prices itself; the listing's current price is ignored.
    return target_price(inputs, costs, fees, vat_registered, target)


def listing_breakdown_at(listing: Listing, price: Decimal, on: date | None = None) -> Breakdown:
    """The profit of this listing if it sold at another `price` (e.g. a competitor's).

    Like the target-price search, actual referral/payment amounts become rates, so the
    fees scale with the price instead of staying fixed at what the listing price paid.
    """
    on = on or timezone.localdate()
    inputs, costs, fees, vat_registered = _engine_inputs(listing, on)
    fees = _actuals_as_rates(fees, listing, on)
    return breakdown(replace(inputs, price=price), costs, fees, vat_registered)


# --- Dashboard ----------------------------------------------------------------------------

# The status of a row, the same five values (and the same rules) as the profit cards.
Status = Literal["loss", "thin", "nocost", "unknown", "ok"]
STATUSES = ("loss", "thin", "nocost", "unknown", "ok")


@dataclass
class DashboardRow:
    """One listing on the dashboard: its breakdown, its status badge and whether the
    profit is only an upper bound (unknown fees or no cost: shown as "at most")."""

    listing: Listing
    breakdown: Breakdown
    status: Status
    upper_bound: bool = False
    # CSS class for the profit and margin text. Presentation, so the view fills it in
    # with web.breakdown.tone_class() (the same rule as the cards).
    tone_class: str = ""
    # Real units sold in the last 30 days (synced orders); None for listings on
    # channels whose orders we do not sync, or when the dashboard did not ask for it.
    sales: SalesSummary | None = None

    @property
    def product_name(self):
        return self.listing.product.display_name


SALES_DAYS = 30


def all_dashboard_rows(account, on: date, with_sales=False) -> list[DashboardRow]:
    """Every listing of `account` with its breakdown. Each listing is resolved ONCE.

    select_related loads product, channel and account in the same query, and the
    prefetch loads every product's costs in one more query, so product.cost_on() needs
    no query of its own. What is left is the fee lookup: 4 queries per listing (fee
    table, size-band table, the seller's override, actual fees), plus 1 when bands apply.
    with_sales=True adds the last 30 days of real sales (2 queries) per Salla listing.
    """
    costs = ProductCost.objects.for_account(account)
    listings = (
        Listing.objects.for_account(account)
        .select_related("product", "channel", "account")
        .prefetch_related(Prefetch("product__costs", queryset=costs))
    )
    rows = []
    for listing in listings:
        result = listing_breakdown(listing, on=on)
        has_cost = listing.product.cost_on(on) is not None
        sales = None
        if with_sales and listing.channel.code in ORDER_CHANNELS:
            sales = sales_summary(account, listing.product, listing.channel,
                                  on - timedelta(days=SALES_DAYS))
        rows.append(DashboardRow(
            listing=listing,
            breakdown=result,
            # Same function as the profit cards (pricing/status.py): they never disagree.
            status=profit_status(result, account.thin_margin_pct, has_cost),
            upper_bound=is_upper_bound(result, has_cost),
            sales=sales,
        ))
    return rows


def _by_name(row):
    """Sort key by product name (current language), then listing id.

    Also the tie-breaker of the other sorts, so the order is always the same.
    """
    return (row.product_name.casefold(), row.listing.id)


def _by_profit(row):
    return (row.breakdown.profit, *_by_name(row))


def _by_margin(row):
    """Margin, worst first. A margin of None (no revenue) cannot be compared, so those
    rows go last: the key starts with True for them, and False sorts before True."""
    margin = row.breakdown.margin_pct
    return (margin is None, margin or ZERO, *_by_name(row))


# The ways the dashboard table can be sorted (all ascending: worst or A first).
SORT_KEYS = {"margin": _by_margin, "profit": _by_profit, "name": _by_name}


def filter_and_sort(rows, channel_code=None, status=None, sort="margin"):
    """Keep the rows that match the filters and sort them.

    An unknown status or sort is ignored (all statuses, margin sort); an unknown channel
    simply matches no row, so the view only passes codes the seller really uses.
    """
    if channel_code:
        rows = [row for row in rows if row.listing.channel.code == channel_code]
    if status in STATUSES:
        rows = [row for row in rows if row.status == status]
    return sorted(rows, key=SORT_KEYS.get(sort, _by_margin))


def dashboard_rows(account, channel_code: str | None = None, status: str | None = None,
                   sort: str = "margin", on: date | None = None) -> list[DashboardRow]:
    """The dashboard table: every listing of `account`, filtered and sorted.

    Default sort: margin ascending (worst first). Filters: channel code and status.
    """
    rows = all_dashboard_rows(account, on or timezone.localdate())
    return filter_and_sort(rows, channel_code, status, sort)


def dashboard_summary(rows) -> dict:
    """The tiles above the table, for a list of DashboardRow.

    The average margin only uses rows whose figures are complete: an upper bound
    ("at most") would make the average look better than it is, so those rows are
    left out and counted in "excluded" (the page says so).
    """
    complete = [
        row.breakdown.margin_pct for row in rows
        if not row.upper_bound and row.breakdown.margin_pct is not None
    ]
    average = q(sum(complete) / len(complete)) if complete else None
    return {
        # Products that have at least one listing (the page says "across N products").
        "products": len({row.listing.product_id for row in rows}),
        "listings": len(rows),
        "loss": sum(1 for row in rows if row.status == "loss"),
        "thin": sum(1 for row in rows if row.status == "thin"),
        "average_margin": average,
        "average_count": len(complete),
        "excluded": len(rows) - len(complete),
    }


# --- Adding products (quick add and file import share this) -------------------------


def create_product(account, *, values, listing_prices, cost=None, own_shipping=None,
                   today=None):
    """Save a new product, its channel listings and optionally its first cost.

    `values` holds the product's text fields (name_en, name_ar, sku, barcode, brand,
    asin, noon_sku). `listing_prices` maps a channel code (e.g. "noon") to the selling
    price in SAR, VAT included. `cost` is the purchase cost in SAR, or None.
    `own_shipping` is what one order costs the seller to ship (every listing gets it),
    or None when not entered. The
    caller checks the input (forms or catalog.importing); this function only saves it,
    inside one transaction, so a failure leaves no half-made product behind.
    """
    today = today or timezone.localdate()
    with transaction.atomic():
        product = Product.objects.create(account=account, source="manual", **values)
        for code, price in listing_prices.items():
            Listing.objects.create(
                account=account, product=product,
                channel=Channel.objects.get(code=code), price=price,
                own_shipping=own_shipping,
            )
        if cost is not None:
            # The import only knows the purchase price; the other parts are zero.
            ProductCost.objects.create(
                account=account, product=product, purchase=cost, effective_from=today,
                inbound_shipping=Decimal("0"), customs=Decimal("0"),
                packaging=Decimal("0"), other=Decimal("0"),
            )
    return product


def existing_skus(account, skus):
    """The SKUs (from `skus`) that this account already uses. One query."""
    return set(
        Product.objects.for_account(account).filter(sku__in=list(skus))
        .values_list("sku", flat=True)
    )
