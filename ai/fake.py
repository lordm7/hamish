"""A fake offer provider for demos and tests: no network, always the same answer."""

import zlib
from decimal import Decimal

from ai.offers import FoundOffer, OfferQuery, SearchResult

# (store name, url) for the three generated offers: noon, amazon.sa, a Salla store.
_SHOPS = (
    ("Noon", "https://www.noon.com/saudi-en/fake-offer"),
    ("Amazon.sa", "https://www.amazon.sa/dp/FAKE000001"),
    ("Tech Zone", "https://techzone.salla.sa/p/fake-offer"),
)


class FakeOfferProvider:
    name = "fake"
    uses_budget = False

    def __init__(self, catalog: dict[str, list[FoundOffer]] | None = None):
        # Optional canned answers, keyed by the English product name.
        self.catalog = catalog or {}

    def search(self, query: OfferQuery) -> SearchResult:
        if query.name_en in self.catalog:
            offers = tuple(self.catalog[query.name_en])
        else:
            offers = self._generated(query)
        return SearchResult(offers=offers, dropped=0, provider=self.name, model="fake-1")

    def _generated(self, query: OfferQuery) -> tuple[FoundOffer, ...]:
        """Three offers whose prices come from a hash of the name (same name, same prices)."""
        title = query.name_en or query.name_ar
        seed = zlib.crc32(title.encode("utf-8"))
        offers = []
        for i, (store, url) in enumerate(_SHOPS):
            # 45001 halala steps = 50.00 .. 500.00; each shop gets a different price.
            halalas = 5000 + (seed * (i + 1) + i * 7919) % 45001
            offers.append(
                FoundOffer(url=url, title=title, store_name=store, price=Decimal(halalas) / 100)
            )
        return tuple(offers)
