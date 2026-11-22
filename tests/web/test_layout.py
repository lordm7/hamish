"""Base layout, landing page, language direction, and the DEBUG-only styleguide.

These tests only check the HTML Django renders. They never need the built CSS file
(web/static/dist/app.css is a build output and is gitignored).
"""

import re
from decimal import Decimal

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


def test_set_language_switches_to_arabic(client, settings):
    # The user is currently browsing in English and clicks "العربية".
    # We must tell the middleware the session language is English, otherwise
    # it falls back to LANGUAGE_CODE (now "ar") and Django's URL resolver
    # cannot resolve /en/ (it only matches the active language's prefix).
    client.cookies.load({settings.LANGUAGE_COOKIE_NAME: "en"})
    response = client.post(reverse("set_language"), {"language": "ar", "next": "/en/"})
    assert response.status_code == 302
    assert response.url == "/ar/"


def test_calculator_renders(client):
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


# --- Fix round 1: engine-backed example, sources, form a11y --------------------------


def test_landing_margin_matches_engine(client):
    """Margin is profit / net revenue (17.00 / 100.00), as the engine computes it."""
    html = client.get("/en/").content.decode()
    assert "17.0%" in html
    assert "14.8%" not in html


def test_landing_example_comes_from_engine():
    from web.views.pages import example_breakdown

    example = example_breakdown()
    assert example["profit"] == Decimal("17.00")
    assert example["margin_pct"] == Decimal("17.00")
    amounts = {row["key"]: row["amount"] for row in example["rows"]}
    assert amounts == {
        "vat": Decimal("-15.00"), "referral": Decimal("-15.00"),
        "fulfilment": Decimal("-12.00"), "cost": Decimal("-45.00"),
        "ads": Decimal("-8.00"), "returns": Decimal("-3.00"),
    }


def test_landing_example_shows_sources_and_estimate_note(client):
    """The example's fees are made up, so they never claim a verified fee table."""
    html = client.get("/en/").content.decode()
    assert html.count("illustrative fee") == 2  # referral, fulfilment
    assert "fee table (verified" not in html
    assert "verified on" not in html
    assert html.count("entered by seller") == 3  # cost, ads, returns
    assert "Illustrative example, not real seller data" in html
    note = re.search(r'<span class="estimate-note">.*?</span></span>', html, re.S).group(0)
    assert re.sub(r"<[^>]+>", "", note).strip() == "Estimate"


def test_login_password_has_no_dangling_describedby(client):
    """allauth's password help text is hidden on our login page, so the input must not
    point aria-describedby at it."""
    html = client.get(reverse("account_login")).content.decode()
    assert "id_password_helptext" not in html


def test_field_errors_are_linked_to_the_input(client):
    response = client.post(
        reverse("account_signup"), {"email": "not-an-email", "password1": "", "password2": ""}
    )
    html = response.content.decode()
    assert 'id="id_email_error"' in html
    assert 'aria-describedby="id_email_error"' in html
    assert 'aria-invalid="true"' in html
