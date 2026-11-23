"""GeminiSearchProvider, offline: httpx.MockTransport and hand-written fixtures."""

import json
from pathlib import Path

import httpx
import pytest

from ai.gemini import GeminiSearchProvider
from ai.offers import OfferQuery, SearchFailed
from integrations.http import client

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "test-key-SECRET-123"
QUERY = OfferQuery(
    name_ar="غلاية",
    name_en="Acme Kettle",
    brand="Acme",
    model_number="K-17",
    barcode="6281234567890",
)


def provider_with(handler) -> GeminiSearchProvider:
    http = client(transport=httpx.MockTransport(handler))
    return GeminiSearchProvider(KEY, "gemini-2.5-flash", http=http)


def serving(fixture: str):
    body = (FIXTURES / fixture).read_text(encoding="utf-8")
    return lambda request: httpx.Response(200, json=json.loads(body))


def test_request_shape():
    seen = []

    def handler(request):
        seen.append(request)
        return serving("gemini_ok.json")(request)

    provider_with(handler).search(QUERY)
    request = seen[0]
    assert request.url.host == "generativelanguage.googleapis.com"
    assert request.url.path == "/v1beta/models/gemini-2.5-flash:generateContent"
    assert request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(request.url)
    body = json.loads(request.content)
    assert body["tools"] == [{"google_search": {}}]
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "6281234567890" in prompt and "SAR" in prompt and "Saudi Arabia" in prompt


def test_parses_grounded_offers():
    result = provider_with(serving("gemini_ok.json")).search(QUERY)
    assert len(result.offers) == 2  # the unlisted domain is dropped
    assert result.dropped == 1
    assert {o.price for o in result.offers} == {129, 135}
    assert {o.store_name for o in result.offers} == {"Noon", "Amazon.sa"}
    assert (result.provider, result.model) == ("gemini", "gemini-2.5-flash")


def test_fenced_json_parsed():
    result = provider_with(serving("gemini_fenced.json")).search(QUERY)
    assert len(result.offers) == 1


def test_not_json_is_bad_response():
    with pytest.raises(SearchFailed) as error:
        provider_with(serving("gemini_not_json.json")).search(QUERY)
    assert error.value.code == "bad_response"


def test_missing_candidates_is_bad_response():
    with pytest.raises(SearchFailed) as error:
        provider_with(lambda request: httpx.Response(200, json={})).search(QUERY)
    assert error.value.code == "bad_response"


def test_timeout_and_http_error():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(SearchFailed) as error:
        provider_with(slow).search(QUERY)
    assert error.value.code == "timeout"
    assert KEY not in str(error.value)

    with pytest.raises(SearchFailed) as error:
        provider_with(lambda request: httpx.Response(429, text="quota")).search(QUERY)
    assert error.value.code == "http_error"
    assert KEY not in str(error.value)


def test_constructor_builds_no_http_client(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("no client in __init__")

    monkeypatch.setattr("ai.gemini.client", boom)
    GeminiSearchProvider(KEY, "gemini-2.5-flash")


def answer(items_text: str, chunks) -> dict:
    """A Gemini response with the given answer text and grounding chunks (None = no metadata)."""
    candidate = {"content": {"role": "model", "parts": [{"text": items_text}]}}
    if chunks is not None:
        candidate["groundingMetadata"] = {"groundingChunks": chunks}
    return {"candidates": [candidate]}


def offer_json(url: str) -> str:
    return json.dumps(
        [{"url": url, "title": "Acme Kettle", "store": "X", "price": 100, "currency": "SAR"}]
    )


def search_with(data: dict):
    return provider_with(lambda request: httpx.Response(200, json=data)).search(QUERY)


def test_prompt_has_no_price_or_cost():
    seen = []

    def handler(request):
        seen.append(request)
        return serving("gemini_ok.json")(request)

    provider_with(handler).search(QUERY)
    prompt = json.loads(seen[0].content)["contents"][0]["parts"][0]["text"]
    # Only the product identity and the word SAR; no amounts from the seller's data.
    for secret in ("49.90", "129.00", "cost", "margin"):
        assert secret not in prompt.lower()


def test_google_redirect_link_is_never_an_offer():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AAA"
    chunks = [{"web": {"uri": redirect, "title": "noon.com"}}]
    result = search_with(answer(offer_json(redirect), chunks))
    assert result.offers == () and result.dropped == 1
    # Other Google hosts are infrastructure too, not shops.
    chunks = [{"web": {"uri": "https://www.google.com/search?q=x", "title": "google.com"}}]
    result = search_with(answer(offer_json("https://www.google.com/shop/1"), chunks))
    assert result.offers == () and result.dropped == 1


def test_fence_with_prose_around_it():
    fenced = "```json\n" + offer_json("https://www.noon.com/p/1") + "\n```"
    text = "Here you go:\n" + fenced + "\nHope it helps."
    chunks = [{"web": {"uri": "https://vertexaisearch.cloud.google.com/x", "title": "noon.com"}}]
    assert len(search_with(answer(text, chunks)).offers) == 1


def test_bare_array_with_prose_around_it():
    text = "Result: " + offer_json("https://www.noon.com/p/1") + " done"
    chunks = [{"web": {"uri": "https://vertexaisearch.cloud.google.com/x", "title": "noon.com"}}]
    assert len(search_with(answer(text, chunks)).offers) == 1


@pytest.mark.parametrize("chunks", [None, []])
def test_no_grounding_drops_everything(chunks):
    result = search_with(answer(offer_json("https://www.noon.com/p/1"), chunks))
    assert result.offers == () and result.dropped == 1


def test_null_grounding_metadata_drops_everything():
    data = answer(offer_json("https://www.noon.com/p/1"), [])
    data["candidates"][0]["groundingMetadata"] = None
    result = search_with(data)
    assert result.offers == () and result.dropped == 1


def test_crafted_titles_add_no_source():
    chunks = [
        {"web": {"uri": "https://vertexaisearch.cloud.google.com/a", "title": "evil.com noon.com"}},
        {"web": {"uri": "https://vertexaisearch.cloud.google.com/b", "title": "noonish"}},
    ]
    result = search_with(answer(offer_json("https://www.noon.com/p/1"), chunks))
    assert result.offers == () and result.dropped == 1


def test_unexpected_validation_error_is_bad_response(monkeypatch):
    def boom(items, sources):
        raise RuntimeError("surprise")

    monkeypatch.setattr("ai.gemini.validate_offers", boom)
    with pytest.raises(SearchFailed) as error:
        provider_with(serving("gemini_ok.json")).search(QUERY)
    assert error.value.code == "bad_response"
