"""Friendly 404/500 pages (they use the site layout) and the calculator rate limit."""

import pytest
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_404_page_uses_layout(settings, language):
    settings.DEBUG = False
    response = Client().get(f"/{language}/no-such-page/")
    assert response.status_code == 404
    html = response.content.decode()
    assert 'data-layout="hamish-base"' in html  # the site layout: header, footer
    # The message is in both languages whichever one is active.
    assert "We could not find that page" in html
    assert "تعذّر العثور على هذه الصفحة" in html
    assert f'href="/{language}/"' in html  # a link home (the language's landing page)


@pytest.mark.django_db
def test_404_for_an_unprefixed_url_still_renders():
    response = Client().get("/no-such-page")
    assert response.status_code == 404
    assert 'data-layout="hamish-base"' in response.content.decode()


def test_500_template_renders_without_context():
    """Django renders 500.html with no request and no context: it must not need either."""
    html = render_to_string("500.html")
    assert "Something went wrong" in html
    assert "حدث خطأ ما" in html  # the Arabic message is always there too
    assert 'href="/"' in html


@pytest.mark.django_db
def test_500_page_is_served_for_a_server_error(settings, monkeypatch):
    settings.DEBUG = False
    monkeypatch.setattr("web.views.pages.LandingView.get", lambda self, request: 1 / 0)
    response = Client(raise_request_exception=False).get("/en/")
    assert response.status_code == 500
    assert "Something went wrong" in response.content.decode()


# --- Rate limit on the public calculator --------------------------------------------------

CALC_POST = {"price": "99", "purchase": "40", "channel": "amazon_sa"}


@pytest.mark.django_db
def test_public_calculator_rate_limited(settings):
    settings.CALCULATOR_RATE = "3/m"
    client = Client()
    url = reverse("calculator")
    for _ in range(3):
        assert client.post(url, CALC_POST).status_code == 200
    response = client.post(url, CALC_POST)
    assert response.status_code == 429
    assert "too many" in response.content.decode().lower()
    # The HTMX (live) version answers 429 with a small friendly partial, not a full page.
    live = client.post(url, CALC_POST, HTTP_HX_REQUEST="true")
    assert live.status_code == 429
    assert "<html" not in live.content.decode()


@pytest.mark.django_db
def test_rate_limit_applies_to_post_only(settings):
    settings.CALCULATOR_RATE = "1/m"
    client = Client()
    url = reverse("calculator")
    for _ in range(5):
        assert client.get(url).status_code == 200


@pytest.mark.django_db
def test_rate_limit_is_per_ip(settings):
    settings.CALCULATOR_RATE = "1/m"
    url = reverse("calculator")
    assert Client(REMOTE_ADDR="10.0.0.1").post(url, CALC_POST).status_code == 200
    assert Client(REMOTE_ADDR="10.0.0.1").post(url, CALC_POST).status_code == 429
    assert Client(REMOTE_ADDR="10.0.0.2").post(url, CALC_POST).status_code == 200


@pytest.mark.django_db
def test_rate_limit_reads_the_client_ip_from_the_proxy_header(settings):
    """Behind the host's proxy REMOTE_ADDR is the proxy; the real client is the last
    X-Forwarded-For entry (the one the proxy added itself)."""
    settings.CALCULATOR_RATE = "1/m"
    url = reverse("calculator")
    first = Client(HTTP_X_FORWARDED_FOR="1.1.1.1, 9.9.9.1")
    other = Client(HTTP_X_FORWARDED_FOR="1.1.1.1, 9.9.9.2")  # same forged first entry
    assert first.post(url, CALC_POST).status_code == 200
    assert first.post(url, CALC_POST).status_code == 429
    assert other.post(url, CALC_POST).status_code == 200
