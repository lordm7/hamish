"""Running a market check: ask the provider, record the offers, confirm or reject them."""

from collections.abc import Iterable
from typing import Literal

from django.db import transaction
from django.utils import timezone

from ai.offers import FoundOffer, OfferSearchProvider, SearchFailed
from ai.validation import domain_of, normalise_url, platform_for
from integrations.models import StoreConnection

from .budget import manual_checks_left, try_spend
from .models import CompetitorOffer, MarketCheck, OfferPrice
from .providers import provider_for, query_for


class BudgetExhausted(Exception):
    """Today's global search budget is used up."""


class ManualLimitReached(Exception):
    """This account has used all its manual checks for today."""


def run_check(product, trigger: str, provider: OfferSearchProvider | None = None) -> MarketCheck:
    """Search for competitor offers for one product and log the run as a MarketCheck."""
    account = product.account
    provider = provider or provider_for(account)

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
    own_domains = {
        domain_of("https://" + c.store_domain)
        for c in StoreConnection.objects.for_account(account).filter(
            provider="salla", status="active"
        )
        if c.store_domain
    }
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
