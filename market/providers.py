"""Which offer search provider an account gets, and the query we send it."""

from django.conf import settings

from ai.fake import FakeOfferProvider
from ai.gemini import GeminiSearchProvider
from ai.offers import OfferQuery, OfferSearchProvider

from .demo import DEMO_CATALOG


def _real_provider() -> OfferSearchProvider | None:
    """The configured real search provider, or None when there is none.

    Only a settings check: GeminiSearchProvider builds its HTTP client on the first
    search, so asking "is a provider available?" costs nothing.
    """
    if settings.MARKET_PROVIDER == "gemini" and settings.GEMINI_API_KEY:
        return GeminiSearchProvider(settings.GEMINI_API_KEY, settings.GEMINI_MODEL)
    return None


def provider_for(account) -> OfferSearchProvider | None:
    """Which provider searches for this account, or None: market check switched off.

    * Demo accounts always get the fake provider with the demo offers (no network,
      no budget).
    * Real sellers get the real provider when one is configured.
    * Otherwise real sellers get the fake provider ONLY if MARKET_FAKE_FOR_REAL_ACCOUNTS
      (development and tests). In production that is off: made-up offers must never be
      written into a real seller's account, so the market check is simply unavailable.
    """
    if account.is_demo:
        return FakeOfferProvider(DEMO_CATALOG)
    real = _real_provider()
    if real is not None:
        return real
    if settings.MARKET_FAKE_FOR_REAL_ACCOUNTS:
        return FakeOfferProvider()
    return None


def market_available(account) -> bool:
    """True when this account can run market checks (a provider exists for it)."""
    return provider_for(account) is not None


def query_for(product) -> OfferQuery:
    """The query for a product: ONLY the five public identity fields.

    Never add costs, prices, margins, sales, SKU or store data here.
    """
    return OfferQuery(
        name_ar=product.name_ar,
        name_en=product.name_en,
        brand=product.brand,
        model_number=product.model_number,
        barcode=product.barcode,
    )
