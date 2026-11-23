"""Plain data types shared by every offer search provider."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class OfferQuery:
    """What we send to a search provider: product identity only, never costs or prices."""

    name_ar: str
    name_en: str
    brand: str
    model_number: str
    barcode: str

    def has_identifiers(self) -> bool:
        """True when brand, model number or barcode is filled in (a name alone is weak)."""
        return any(v.strip() for v in (self.brand, self.model_number, self.barcode))


@dataclass(frozen=True)
class FoundOffer:
    """One competitor offer that already passed validation. The price is in SAR."""

    url: str
    title: str
    store_name: str
    price: Decimal


@dataclass(frozen=True)
class SearchResult:
    """Validated offers plus how many raw items were dropped, and who produced them."""

    offers: tuple[FoundOffer, ...]
    dropped: int
    provider: str
    model: str


class SearchFailed(Exception):
    """The provider could not give a usable answer.

    `code` is "timeout", "http_error" or "bad_response".
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class OfferSearchProvider(Protocol):
    """Anything that can search for offers (the real Gemini one, or the fake)."""

    name: str
    uses_budget: bool  # True when each search costs real quota

    def search(self, query: OfferQuery) -> SearchResult: ...
