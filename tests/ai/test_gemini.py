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
    name_ar="غلاية", name_en="Acme Kettle", brand="Acme", model_number="K-17", barcode="6281234567890"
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
        return httpx.Response(200, json=json.loads((FIXTURES / "gemini_ok.json").read_text("utf-8")))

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
