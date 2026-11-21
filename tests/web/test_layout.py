"""Base layout, landing page, language direction, and the DEBUG-only styleguide.

These tests only check the HTML Django renders. They never need the built CSS file
(web/static/dist/app.css is a build output and is gitignored).
"""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_landing_renders(client):
    response = client.get("/en/")
    assert response.status_code == 200
    html = response.content.decode()
    assert "Hamish" in html
    # The honest disclaimer and the sign-up CTA are part of the landing contract.
    assert "not financial advice" in html
    assert reverse("account_signup") in html


def test_arabic_sets_rtl(client):
    response = client.get("/ar/")
    assert response.status_code == 200
    html = response.content.decode()
    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html


def test_english_sets_ltr(client):
    html = client.get("/en/").content.decode()
    assert 'dir="ltr"' in html
    assert 'lang="en"' in html


def test_login_page_uses_base_layout(client):
    response = client.get(reverse("account_login"))
    assert response.status_code == 200
    html = response.content.decode()
    # Marker that only our base.html renders, plus the vendored HTMX and CSRF header.
    assert 'data-layout="hamish-base"' in html
    assert "vendor/htmx.min.js" in html
    assert "X-CSRFToken" in html
    assert 'name="login"' in html


def test_signup_page_uses_base_layout(client):
    html = client.get(reverse("account_signup")).content.decode()
    assert 'data-layout="hamish-base"' in html


def test_language_switch_posts_to_set_language(client):
    html = client.get("/en/").content.decode()
    assert f'action="{reverse("set_language")}"' in html
    assert 'name="language"' in html


def test_set_language_switches_to_arabic(client):
    response = client.post(reverse("set_language"), {"language": "ar", "next": "/en/"})
    assert response.status_code == 302
    assert response.url == "/ar/"


def test_calculator_stub_renders(client):
    response = client.get("/en/calculator/")
    assert response.status_code == 200
    assert 'data-layout="hamish-base"' in response.content.decode()


def test_styleguide_only_in_debug(client, settings):
    settings.DEBUG = False
    assert client.get("/en/_styleguide/").status_code == 404
    settings.DEBUG = True
    response = client.get("/en/_styleguide/")
    assert response.status_code == 200
    html = response.content.decode()
    for marker in ("badge-loss", "badge-thin", "badge-ok", "badge-unknown", "waterfall-row"):
        assert marker in html
