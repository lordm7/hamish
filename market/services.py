"""Running a market check: ask the provider, record the offers, confirm or reject them."""

from collections.abc import Iterable
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from django.db import transaction
from django.utils import timezone

from ai.offers import FoundOffer, OfferSearchProvider, SearchFailed
from ai.validation import domain_of, normalise_url, platform_for
from catalog.models import Listing
from catalog.services import listing_breakdown_at
from integrations.models import StoreConnection
from pricing.market import ALERT_KINDS, Verdict, market_verdict
from pricing.status import is_upper_bound

from .budget import manual_checks_left, try_spend
from .models import FRESH_DAYS, CompetitorOffer, MarketCheck, OfferPrice, PriceAlertDismissal
from .providers import provider_for, query_for


class BudgetExhausted(Exception):
    """Today's global search budget is used up."""


class ManualLimitReached(Exception):
    """This account has used all its manual checks for today."""


class MarketUnavailable(Exception):
    """No search provider is configured for this account (see providers.provider_for)."""


def run_check(product, trigger: str, provider: OfferSearchProvider | None = None) -> MarketCheck:
    """Search for competitor offers for one product and log the run as a MarketCheck.

    Raises MarketUnavailable (and writes nothing) when no provider exists for the account.
    """
    account = product.account
    provider = provider or provider_for(account)
    if provider is None:
        raise MarketUnavailable  # nothing is written: no fake offers for real sellers

    # Manual checks are limited per account; check first so nothing is written.
    if trigger == "manual" and manual_checks_left(account) == 0:
        raise ManualLimitReached

    started = timezone.now()
    check = MarketCheck(
        account=account, product=product, trigger=trigger,
        started_at=started, provider=provider.name,
    )

    # Only providers that cost real quota use the shared daily budget.
    if provider.uses_budget and not try_spend():
        if trigger == "manual":
            raise BudgetExhausted
        check.status = "skipped_budget"
        check.finished_at = timezone.now()
        check.save()
        return check

    try:
        result = provider.search(query_for(product))
    except SearchFailed as exc:
        # The provider already counted the search, so the budget stays spent.
        check.status = "failed"
        check.error_code = exc.code
        check.finished_at = timezone.now()
        check.save()
        return check

    # One transaction: offers and the check row are saved together or not at all.
    with transaction.atomic():
        stored = record_offers(product, result.offers, started)
        check.status = "done"
        check.model = result.model
        check.kept = stored
        # Offers we skipped (own store, rejected, duplicates) count as dropped.
        check.dropped = result.dropped + (len(result.offers) - stored)
        check.found = check.kept + check.dropped
        check.finished_at = timezone.now()
        check.save()
    return check


@transaction.atomic
def record_offers(product, offers: Iterable[FoundOffer], seen_at) -> int:
    """Store offers for a product: new ones as pending, known ones get a new price.

    Returns how many offers were stored or updated (skipped ones are not counted).
    """
    account = product.account
    # The seller's own Salla store is not a competitor.
    # store_domain may or may not carry its scheme ("https://demo-store.salla.sa").
    own_domains = {
        domain_of(c.store_domain if "://" in c.store_domain else "https://" + c.store_domain)
        for c in StoreConnection.objects.for_account(account).filter(
            provider="salla", status="active"
        )
        if c.store_domain
    }
    # A path-style store (https://salla.sa/<store>) has no domain of its own: never let
    # the bare platform domain exclude every Salla offer.
    own_domains.discard("salla.sa")
    own_domains.discard("")
    stored_count = 0
    seen_urls = set()  # a URL appearing twice in one batch is recorded once
    for found in offers:
        url = normalise_url(found.url)
        if url is None or domain_of(url) in own_domains or url in seen_urls:
            continue
        seen_urls.add(url)
        stored, created = CompetitorOffer.objects.for_account(account).get_or_create(
            product=product,
            url=url,
            defaults={
                "account": account,
                "domain": domain_of(url),
                "platform": platform_for(domain_of(url)),
                "store_name": found.store_name,
                "title": found.title,
                "latest_price": found.price,
                "last_seen": seen_at,
            },
        )
        if stored.status == "rejected":
            continue  # the seller said this is not the same product: touch nothing
        if not created:
            stored.latest_price = found.price
            stored.last_seen = seen_at
            stored.title = found.title
            stored.store_name = found.store_name
            stored.save(update_fields=["latest_price", "last_seen", "title", "store_name"])
        OfferPrice.objects.create(
            account=account, offer=stored, price=found.price, seen_at=seen_at
        )
        stored_count += 1
    return stored_count


def set_offer_status(offer: CompetitorOffer, status: Literal["confirmed", "rejected"]) -> None:
    """The seller confirms (same product) or rejects (different product) an offer."""
    offer.status = status
    offer.save(update_fields=["status"])


def last_done_check(product) -> MarketCheck | None:
    """The most recent successful check for a product, or None."""
    return (
        MarketCheck.objects.for_account(product.account)
        .filter(product=product, status="done")
        .order_by("-started_at")
        .first()
    )


# --- Verdict, alerts and the nav bell ------------------------------------------------------


def _fresh_cutoff(today):
    """Offers last seen before this date are too old to count."""
    return today - timedelta(days=FRESH_DAYS)


def fresh_confirmed_prices(product, today=None) -> list[Decimal]:
    """Prices of this product's confirmed offers seen within FRESH_DAYS, cheapest first."""
    today = today or timezone.localdate()
    offers = CompetitorOffer.objects.for_account(product.account).filter(
        product=product, status="confirmed", last_seen__date__gte=_fresh_cutoff(today)
    )
    return sorted(o.latest_price for o in offers)


def listing_verdict(listing, prices: list[Decimal] | None = None, today=None) -> Verdict:
    """The market verdict for one listing against the cheapest fresh confirmed price."""
    today = today or timezone.localdate()
    if prices is None:
        prices = fresh_confirmed_prices(listing.product, today)
    cheapest = prices[0] if prices else None

    has_cost = listing.product.cost_on(today) is not None
    target = listing.account.target_margin_pct
    if cheapest is None:
        return market_verdict(listing.price, None, None, target, upper_bound=not has_cost)

    at_cheapest = listing_breakdown_at(listing, cheapest, today)
    # Same "at most" rule as the profit cards and the dashboard.
    upper_bound = is_upper_bound(at_cheapest, has_cost)

    at_listing = at_headroom = None
    if listing.price <= cheapest:
        at_listing = listing_breakdown_at(listing, listing.price, today)
        if cheapest - 1 > listing.price:
            at_headroom = listing_breakdown_at(listing, cheapest - 1, today)
    # Fee bands can differ by price, so incomplete fees at the listing or headroom price
    # also make the profit there an upper bound (no headroom suggestion).
    for extra in (at_listing, at_headroom):
        if extra is not None and is_upper_bound(extra):
            upper_bound = True
    return market_verdict(listing.price, cheapest, at_cheapest, target, upper_bound,
                          at_headroom, at_listing)


def verdicts_for_rows(account, listings, today=None) -> dict[int, Verdict]:
    """The market verdict of many listings (the dashboard), keyed by listing id.

    The account's fresh confirmed offers are loaded in ONE query and grouped by product
    here, so the number of offer queries does not grow with the number of listings.
    """
    today = today or timezone.localdate()
    prices_by_product: dict[int, list[Decimal]] = {}
    fresh = CompetitorOffer.objects.for_account(account).filter(
        status="confirmed", last_seen__date__gte=_fresh_cutoff(today))
    for product_id, price in fresh.values_list("product_id", "latest_price"):
        prices_by_product.setdefault(product_id, []).append(price)
    return {
        listing.pk: listing_verdict(
            listing, sorted(prices_by_product.get(listing.product_id, [])), today)
        for listing in listings
    }


def alert_is_active(listing, verdict: Verdict) -> bool:
    """An alert shows for a cheaper/squeezed/losing verdict, unless the seller dismissed
    it and the competitor has not got cheaper since."""
    if verdict.kind not in ALERT_KINDS:
        return False
    dismissal = PriceAlertDismissal.objects.for_account(listing.account).filter(
        listing=listing
    ).first()
    return not (dismissal and verdict.competitor_price >= dismissal.cheapest_at_dismissal)


def dismiss_alert(listing, verdict: Verdict) -> None:
    """Hide the alert until the cheapest competitor price drops below today's."""
    if verdict.kind not in ALERT_KINDS:
        return  # nothing to dismiss (and no competitor price to remember)
    PriceAlertDismissal.objects.for_account(listing.account).update_or_create(
        listing=listing,
        defaults={"account": listing.account, "cheapest_at_dismissal": verdict.competitor_price},
    )


def _alert_listings(account, today) -> list[tuple[int, int]]:
    """(listing id, product id) of every listing with an active alert, without the engine.

    All three alert kinds mean "the listing price is above the cheapest fresh confirmed
    price", unless the seller dismissed it and the competitor has not got cheaper since.
    Offers, listings and dismissals are each loaded in one query, whatever the number
    of listings.
    """
    cheapest = {}  # product id -> cheapest fresh confirmed price
    fresh = CompetitorOffer.objects.for_account(account).filter(
        status="confirmed", last_seen__date__gte=_fresh_cutoff(today))
    for product_id, price in fresh.values_list("product_id", "latest_price"):
        if product_id not in cheapest or price < cheapest[product_id]:
            cheapest[product_id] = price

    dismissed = dict(
        PriceAlertDismissal.objects.for_account(account).values_list(
            "listing_id", "cheapest_at_dismissal"
        )
    )
    alerts = []
    for listing_id, product_id, price in Listing.objects.for_account(account).values_list(
        "id", "product_id", "price"
    ):
        low = cheapest.get(product_id)
        if low is None or price <= low:
            continue
        if listing_id in dismissed and low >= dismissed[listing_id]:
            continue
        alerts.append((listing_id, product_id))
    return alerts


def bell_count(account, today=None) -> int:
    """The nav bell: offers waiting for confirmation + listings with an active alert.

    Runs on every page, so it never calls the profit engine (see _alert_listings).
    """
    today = today or timezone.localdate()
    pending = CompetitorOffer.objects.for_account(account).filter(status="pending").count()
    return pending + len(_alert_listings(account, today))


def attention_product_ids(account, today=None) -> set[int]:
    """Products with a pending offer or an active alert: the ones the Market page lists."""
    today = today or timezone.localdate()
    pending = CompetitorOffer.objects.for_account(account).filter(
        status="pending").values_list("product_id", flat=True)
    return set(pending) | {product_id for _, product_id in _alert_listings(account, today)}
