from decimal import Decimal

from ai.fake import FakeOfferProvider
from ai.offers import FoundOffer, OfferQuery


def _query(name_en="Kettle"):
    return OfferQuery(name_ar="غلاية", name_en=name_en, brand="", model_number="", barcode="")


def test_fake_is_deterministic():
    provider = FakeOfferProvider()
    first, second = provider.search(_query()), provider.search(_query())
    assert first == second
    assert len(first.offers) == 3
    assert all(Decimal("50") <= o.price <= Decimal("500") for o in first.offers)


def test_fake_uses_catalog():
    offer = FoundOffer(url="https://noon.com/x", title="T", store_name="Noon", price=Decimal("10"))
    provider = FakeOfferProvider({"Kettle": [offer]})
    assert provider.search(_query()).offers == (offer,)
    assert len(provider.search(_query("Other")).offers) == 3


def test_fake_spends_no_budget():
    assert FakeOfferProvider().uses_budget is False
