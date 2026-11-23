"""The real offer search: Gemini with Google Search grounding, over plain REST.

No SDK: one POST per search. The model can invent shops and prices, so its answer is
only trusted after `validate_offers` checks every link against the sources Google
cites in the response (grounding metadata).

Architecture notes:
* `ai/` imports no Django. It does use `integrations.http` (a plain module that imports
  no Django either) so every request goes through the allow-listed client.
* The API key goes in a header, never in the URL, and never into an error message.
"""

import json
import re

from ai.offers import OfferQuery, SearchFailed, SearchResult
from ai.validation import _is_or_under, domain_of, validate_offers
from integrations.http import HostNotAllowed, HttpError, RequestTimeout, client

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
SEARCH_TIMEOUT_SECONDS = 30
# A ```json ... ``` block anywhere in the answer (models often add prose around it).
_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
# Google's own hosts (grounding redirect links, search pages) are plumbing, never a shop.
_GOOGLE_BASES = ("google.com", "googleapis.com")


def build_prompt(query: OfferQuery) -> str:
    """The question we ask. Only the product's public identity goes in, never money."""
    lines = []
    for label, value in (
        ("Arabic name", query.name_ar),
        ("English name", query.name_en),
        ("Brand", query.brand),
        ("Model number", query.model_number),
        ("Barcode (EAN/UPC)", query.barcode),
    ):
        if value.strip():
            lines.append(f"- {label}: {value.strip()}")
    product = "\n".join(lines)
    return (
        "Find current offers for sale in Saudi Arabia, priced in SAR, for exactly this "
        "product (not bundles, used, refurbished or other variants). Use every "
        "identifier below to be sure it is the same product.\n"
        f"{product}\n\n"
        "Answer ONLY with a JSON array, no other text. Each item must be an object "
        'with the keys "url", "title", "store", "price" (a number in SAR) and '
        '"currency" (the currency code). Use [] if you find nothing.'
    )


def _answer_text(data: dict) -> str:
    """All text parts of the first candidate, joined."""
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


def _parse_items(text: str) -> list:
    """The JSON array in the model's answer: the fenced block if there is one, else
    the text from the first "[" to the last "]"."""
    match = _FENCE.search(text)
    if match:
        text = match.group(1)
    else:
        start, end = text.find("["), text.rfind("]")
        if start != -1 and end > start:
            text = text[start : end + 1]
    items = json.loads(text)
    if not isinstance(items, list):
        raise SearchFailed("bad_response")
    return items


def _source_domains(data: dict) -> set[str]:
    """Domains Google says it used. The uri is often a Google redirect link, so a
    chunk title that looks like a domain ("noon.com") counts too."""
    domains: set[str] = set()
    metadata = data["candidates"][0].get("groundingMetadata") or {}
    for chunk in metadata.get("groundingChunks") or []:
        web = chunk.get("web") or {}
        if web.get("uri"):
            domains.add(domain_of(web["uri"]))
        title = str(web.get("title", "")).strip().lower()
        if "." in title and " " not in title:
            domains.add(title.removeprefix("www."))
    domains.discard("")
    # The uri host is usually Google's redirect host: never accept it as a source.
    return {d for d in domains if not any(_is_or_under(d, b) for b in _GOOGLE_BASES)}


class GeminiSearchProvider:
    name = "gemini"
    uses_budget = True  # every search spends free-tier quota

    def __init__(self, api_key: str, model: str, http=None):
        # `http` has no type hint on purpose: ai/ must not import httpx (or its types).
        # Cheap on purpose: market_available() may build one per product. The HTTP
        # client is created on the first search.
        self._api_key = api_key
        self.model = model
        self._http = http

    def search(self, query: OfferQuery) -> SearchResult:
        if self._http is None:
            self._http = client(timeout=SEARCH_TIMEOUT_SECONDS)
        body = {
            "contents": [{"parts": [{"text": build_prompt(query)}]}],
            "tools": [{"google_search": {}}],
        }
        try:
            response = self._http.post(
                f"{BASE_URL}/{self.model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self._api_key},
            )
        except RequestTimeout:
            raise SearchFailed("timeout") from None
        except (HttpError, HostNotAllowed):
            # `from None`: the original error text must not travel anywhere.
            raise SearchFailed("http_error") from None
        if not response.is_success:
            raise SearchFailed("http_error")
        try:
            data = response.json()
            items = _parse_items(_answer_text(data))
            sources = _source_domains(data)
            offers, dropped = validate_offers(items, sources)
        except SearchFailed:
            raise
        except Exception:  # messy model output must never crash a check
            raise SearchFailed("bad_response") from None
        return SearchResult(
            offers=tuple(offers), dropped=dropped, provider=self.name, model=self.model
        )
