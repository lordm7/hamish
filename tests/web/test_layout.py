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


# --- Coral landing page (2026-11-23 redesign) ---------------------------------------


def test_landing_has_section_anchors_for_the_nav(client):
    """The floating nav links to #features, #market and #how, so those ids must exist."""
    html = client.get("/en/").content.decode()
    for anchor in ("features", "market", "how"):
        assert f'href="#{anchor}"' in html
        assert f'id="{anchor}"' in html


def test_landing_target_price_comes_from_engine(client):
    """The "Target price" tile shows the engine's answer for the example, not a typed number."""
    from web.views.pages import example_target

    target = example_target()
    assert target == {"margin_pct": Decimal("25"), "price": Decimal("130.32")}
    response = client.get("/en/")
    assert response.context["target"] == target
    assert "130.32" in response.content.decode()


def test_landing_closing_summary_adds_up(client):
    """Price + (fees, VAT and costs) = profit, for the same engine-backed example."""
    context = client.get("/en/").context
    assert context["example_costs"] == Decimal("-98.00")
    assert context["example"]["price"] + context["example_costs"] == context["example"]["profit"]


def test_fee_sources_lists_only_published_tables_newest_date_first():
    """Only tables with a source URL count; each channel shows its newest checked date."""
    from datetime import date

    from tests.factories import make_schedule
    from web.views.pages import fee_sources

    make_schedule("amazon_sa", verified_on=date(2026, 10, 1))
    make_schedule("amazon_sa", category_code="electronics", verified_on=date(2026, 11, 5))
    make_schedule("noon", verified_on=date(2026, 11, 9))
    make_schedule("salla", source_url="", verified_on=date(2026, 11, 20))  # no source: left out

    sources = fee_sources()
    assert [(s["name"], s["verified_on"]) for s in sources] == [
        ("Noon", date(2026, 11, 9)),
        ("Amazon.sa", date(2026, 11, 5)),
    ]


def test_landing_shows_real_fee_source_dates(client):
    from datetime import date

    from tests.factories import make_schedule

    make_schedule("amazon_sa", verified_on=date(2026, 11, 21))
    html = client.get("/en/").content.decode()
    assert "Fee tables we check" in html
    assert "verified <bdi>21 Nov 2026</bdi>" in html
    assert "Fee tables are being loaded." not in html


def test_landing_without_fee_tables_says_so(client):
    html = client.get("/en/").content.decode()
    assert "Fee tables are being loaded." in html
    assert "Every fee has a source" not in html  # the floating card needs a real date


def test_landing_has_no_invented_social_proof(client):
    """Agreed with the user: no made-up user counts, reviews, ratings or customer logos."""
    html = client.get("/en/").content.decode().lower()
    for phrase in ("trusted by", "happy customers", "reviews", "rating", "★", "40k", "+ sellers"):
        assert phrase not in html, phrase
    # Every pictured number that is not engine output is labelled as an example.
    assert "numbers in these pictures are examples." in html


def test_landing_nav_follows_sign_in_state(client):
    from tests.factories import DEFAULT_PASSWORD, make_account, make_user

    html = client.get("/en/").content.decode()
    assert reverse("account_login") in html
    user = make_user()
    make_account(user=user)
    client.login(email=user.email, password=DEFAULT_PASSWORD)
    html = client.get("/en/").content.decode()
    assert reverse("dashboard") in html
    assert f'href="{reverse("account_login")}"' not in html


# ---- App frame: sidebar for signed-in sellers (docs/design/app-design-system.html)

def _signed_in(client):
    from tests.factories import DEFAULT_PASSWORD, make_account, make_user

    user = make_user()
    account = make_account(user=user)
    client.login(email=user.email, password=DEFAULT_PASSWORD)
    return account


def test_signed_in_pages_use_the_sidebar_frame(client):
    _signed_in(client)
    html = client.get(reverse("dashboard")).content.decode()
    assert 'id="app-sidebar"' in html
    assert 'class="app-topbar"' in html          # the phone menu bar
    assert "js/app.js" in html                    # the drawer script
    # The current page is marked for screen readers and styling.
    assert re.search(r'href="/en/dashboard/" aria-current="page"', html)
    # Sign out stays a POST form (allauth refuses GET).
    assert f'action="{reverse("account_logout")}"' in html


def test_visitors_keep_the_public_header(client):
    html = client.get(reverse("calculator")).content.decode()
    assert 'id="app-sidebar"' not in html
    assert reverse("account_login") in html


def test_landing_keeps_its_own_nav_when_signed_in(client):
    _signed_in(client)
    html = client.get("/en/").content.decode()
    assert 'id="app-sidebar"' not in html
    assert "lp-nav" in html


def test_sidebar_shows_salla_only_when_connected(client):
    from integrations.models import StoreConnection

    account = _signed_in(client)
    assert ">Connected<" not in client.get(reverse("dashboard")).content.decode()
    StoreConnection.objects.create(account=account, provider="salla", merchant_id="M-1")
    assert ">Connected<" in client.get(reverse("dashboard")).content.decode()


def test_sidebar_is_translated(client):
    _signed_in(client)
    html = client.get("/ar/dashboard/").content.decode()
    for word in ("القائمة", "أدوات", "لوحة المتابعة", "فحص السوق", "افتح القائمة"):
        assert word in html


# ---- Public pages share the landing's coral nav and footer (partials/nav.html, footer.html)

@pytest.mark.parametrize("name", ["account_login", "account_signup", "calculator", "privacy"])
def test_public_pages_use_the_coral_nav_and_footer(client, name):
    html = client.get(reverse(name)).content.decode()
    assert 'class="lp-nav"' in html
    assert 'class="lp-footer"' in html
    # Section links lead back to the home page sections.
    assert f'href="{reverse("landing")}#features"' in html


def test_sign_in_uses_the_coral_card(client):
    html = client.get(reverse("account_login")).content.decode()
    assert "auth-card" in html
    assert "ledger" not in html


def test_calculator_is_marked_current_in_the_nav(client):
    html = client.get(reverse("calculator")).content.decode()
    assert re.search(r'href="/en/calculator/" aria-current="page"', html)


def test_unknown_page_keeps_the_public_frame(client):
    response = client.get("/en/no-such-page/")
    assert response.status_code == 404
    assert 'class="lp-nav"' in response.content.decode()


def test_sign_in_says_remember_me_in_sentence_case(client):
    html = client.get(reverse("account_login")).content.decode()
    assert "Remember me" in html
    assert "Remember Me" not in html


def test_arabic_landing_example_screens_use_arabic_channel_names(client):
    html = client.get("/ar/").content.decode()
    assert "أمازون السعودية" in html
    assert "<small>نون</small>" in html

