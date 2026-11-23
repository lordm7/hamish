"""Which search provider an account gets, and what a query may contain."""

import dataclasses

from market.providers import provider_for, query_for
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
