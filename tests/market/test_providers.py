"""Which search provider an account gets, and what a query may contain."""

import dataclasses

from market.providers import market_available, provider_for, query_for
from tests.factories import make_account, make_listing, make_product


def test_demo_account_gets_fake_even_with_key(settings, db):
    settings.MARKET_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = "secret"
    account = make_account("Demo")
    account.is_demo = True
    assert provider_for(account).name == "fake"


def test_no_key_falls_back_to_fake(settings, db):
    settings.MARKET_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = ""
    assert provider_for(make_account("Shop")).name == "fake"


def test_production_without_real_provider_is_off_for_real_sellers(settings, db):
    """No fake offers in a real seller's account: provider_for answers None."""
    settings.MARKET_FAKE_FOR_REAL_ACCOUNTS = False  # production (DEBUG off)
    settings.MARKET_PROVIDER = "fake"
    shop = make_account("Shop")
    assert provider_for(shop) is None
    assert market_available(shop) is False
    settings.MARKET_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = ""
    assert provider_for(shop) is None


def test_demo_keeps_fake_in_production(settings, db):
    settings.MARKET_FAKE_FOR_REAL_ACCOUNTS = False
    demo = make_account("Demo")
    demo.is_demo = True
    assert provider_for(demo).name == "fake"
    assert market_available(demo) is True


def test_query_has_only_public_fields(db):
    from ai.offers import OfferQuery

    assert {f.name for f in dataclasses.fields(OfferQuery)} == {
        "name_ar", "name_en", "brand", "model_number", "barcode",
    }
    account = make_account("Shop")
    product = make_product(
        account, sku="SECRET-SKU-77", name_en="Kettle", brand="Acme",
        model_number="K1", barcode="123",
    )
    make_listing(product, price="987.65")
    text = repr(query_for(product))
    assert "SECRET-SKU-77" not in text
    assert "987" not in text
    assert "Acme" in text


def test_gemini_chosen_with_key(settings, db):
    settings.MARKET_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = "secret"
    settings.GEMINI_MODEL = "gemini-2.5-flash"
    provider = provider_for(make_account("Shop"))
    assert provider.name == "gemini"
    assert provider.model == "gemini-2.5-flash"


def test_market_available_builds_no_http_client(settings, db, monkeypatch):
    """market_available runs once per due product: it must stay a cheap settings check."""

    def boom(*args, **kwargs):
        raise AssertionError("no HTTP client while checking availability")

    monkeypatch.setattr("integrations.http.client", boom)
    monkeypatch.setattr("ai.gemini.client", boom)
    settings.MARKET_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = "secret"
    assert market_available(make_account("Shop")) is True
