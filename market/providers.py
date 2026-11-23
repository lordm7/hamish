"""Which offer search provider an account gets, and the query we send it."""

from django.conf import settings

from ai.fake import FakeOfferProvider
from ai.offers import OfferQuery, OfferSearchProvider

from .demo import DEMO_CATALOG


def provider_for(account) -> OfferSearchProvider:
    """Demo accounts always get the fake provider (no network, no budget)."""
    if account.is_demo:
        return FakeOfferProvider(DEMO_CATALOG)
    if settings.MARKET_PROVIDER == "gemini" and settings.GEMINI_API_KEY:
        # Task 10: return GeminiSearchProvider(...) here (imported lazily).
        # Until it exists, fall back to the fake provider.
        return FakeOfferProvider()
    return FakeOfferProvider()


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
