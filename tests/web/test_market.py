"""The Market check section on the product page: check now, confirm, reject."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from ai.offers import SearchFailed, SearchResult
from market.models import CompetitorOffer, MarketCheck
from tests.factories import make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture(autouse=True)
def _limits(settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 20
    settings.MARKET_MANUAL_PER_ACCOUNT_DAILY = 3
    settings.MARKET_PROVIDER = "fake"


@pytest.fixture
def seller(client, two_accounts):
    account_a, _ = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a


@pytest.fixture
def product(seller):
    _, account = seller
    return make_product(account, sku="M-1", name_en="Kettle")


def make_offer(product, price="99", status="pending", url="https://noon.com/x", days_ago=0):
    return CompetitorOffer.objects.create(
        account=product.account, product=product, url=url, domain="noon.com",
        platform="noon", store_name="TechZone", title="Kettle", status=status,
        latest_price=Decimal(price), last_seen=timezone.now() - timedelta(days=days_ago),
    )


def check_url(product):
    return reverse("market_check", args=[product.pk])


def test_check_now_htmx_returns_section_with_pending_rows(seller, product):
    client, _ = seller
    response = client.post(check_url(product), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == f"#market-{product.pk}"
    html = response.content.decode()
    assert f'id="market-{product.pk}"' in html
    assert "Is this your product?" in html
    assert CompetitorOffer.objects.for_account(product.account).filter(
        status="pending").count() == 3
    assert "Market check done: 3 new matches to review." in html


def test_check_now_without_js_redirects_to_product(seller, product):
    client, _ = seller
    response = client.post(check_url(product))
    assert response.status_code == 302
    assert response.url.startswith(reverse("product_detail", args=[product.pk]))


def test_confirm_then_verdict_shows(seller, product):
    client, _ = seller
    make_schedule("noon")
    make_cost(product, purchase="20")
    make_listing(product, "noon", price="150")
    offer = make_offer(product, price="130")
    response = client.post(reverse("offer_confirm", args=[offer.pk]), **HX)
    offer.refresh_from_db()
    assert offer.status == "confirmed"
    html = response.content.decode()
    assert "Cheaper competitor" in html
    assert "130.00" in html


def test_reject_removes_row(seller, product):
    client, _ = seller
    offer = make_offer(product)
    response = client.post(reverse("offer_reject", args=[offer.pk]), **HX)
    offer.refresh_from_db()
    assert offer.status == "rejected"
    assert "TechZone" not in response.content.decode()


class CountingProvider:
    name = "stub"
    uses_budget = True

    def __init__(self):
        self.calls = 0

    def search(self, query):
        self.calls += 1
        return SearchResult(offers=(), dropped=0, provider="stub", model="stub")


def test_budget_message(seller, product, settings, monkeypatch):
    client, _ = seller
    settings.MARKET_SEARCH_DAILY_LIMIT = 0
    stub = CountingProvider()
    monkeypatch.setattr("market.services.provider_for", lambda account: stub)
    response = client.post(check_url(product), **HX)
    assert "Daily search limit reached. Next check tomorrow." in response.content.decode()
    assert stub.calls == 0


def test_manual_limit_message(seller, product, settings):
    client, _ = seller
    settings.MARKET_MANUAL_PER_ACCOUNT_DAILY = 1
    client.post(check_url(product), **HX)
    response = client.post(check_url(product), **HX)
    assert "You&#x27;ve used today&#x27;s manual checks. Next check tomorrow." in (
        response.content.decode())
    assert MarketCheck.objects.for_account(product.account).count() == 1


def test_failed_search_message(seller, product, monkeypatch):
    class Failing(CountingProvider):
        def search(self, query):
            raise SearchFailed("boom")

    monkeypatch.setattr("market.services.provider_for", lambda account: Failing())
    client, _ = seller
    response = client.post(check_url(product), **HX)
    assert "The search didn&#x27;t work this time. Please try again later." in (
        response.content.decode())


def test_demo_data_badge_with_fake_provider(seller, product):
    client, _ = seller
    client.post(check_url(product), **HX)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "Demo data" in html
    assert "Google search" not in html


def test_check_now_when_market_check_is_off(seller, product, settings):
    """Production with no real provider: no button, a clear message, nothing written."""
    settings.MARKET_FAKE_FOR_REAL_ACCOUNTS = False
    client, _ = seller
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "Market check isn't switched on yet." in html
    assert check_url(product) not in html  # no Check-now form
    response = client.post(check_url(product), **HX)
    assert "Market check isn&#x27;t switched on yet." in response.content.decode()
    assert not CompetitorOffer.objects.for_account(product.account).exists()
    assert not MarketCheck.objects.for_account(product.account).exists()


def test_stale_confirmed_offer_marked_not_seen_recently(seller, product):
    client, _ = seller
    make_offer(product, status="confirmed", days_ago=30)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "not seen recently" in html


def test_section_on_product_page_with_no_data(seller, product):
    client, _ = seller
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert f'id="market-{product.pk}"' in html
    assert "Prices as shown, delivery not included." in html


def test_get_not_allowed(seller, product):
    client, _ = seller
    offer = make_offer(product)
    for name, obj in (("market_check", product), ("offer_confirm", offer),
                      ("offer_reject", offer)):
        assert client.get(reverse(name, args=[obj.pk])).status_code == 405


def test_other_sellers_offer_is_404(seller, two_accounts):
    client, _ = seller
    other = make_product(two_accounts[1], sku="B-9")
    offer = make_offer(other)
    assert client.post(reverse("offer_confirm", args=[offer.pk])).status_code == 404
    assert client.post(check_url(other)).status_code == 404


def test_arabic_section_is_translated(seller, product):
    """The Arabic page shows the translated section, with no English UI strings left."""
    client, _ = seller
    make_schedule("noon")
    make_cost(product, purchase="20")
    make_listing(product, "noon", price="150")
    make_offer(product, price="130", status="confirmed", url="https://noon.com/a")
    make_offer(product, price="120", url="https://noon.com/b")
    client.post(check_url(product))  # also adds the demo offers
    html = client.get(f"/ar/products/{product.pk}/").content.decode()
    assert "فحص السوق" in html
    for english in ("Check now", "Is this your product?", "Cheaper competitor",
                    "Confirmed competitors", "delivery not included", "manual check"):
        assert english not in html


def test_done_message_counts_only_new_matches(seller, product, monkeypatch):
    """An older pending offer is not "new": a check that finds nothing new says 0."""
    client, _ = seller
    make_offer(product)  # waiting from an earlier check
    monkeypatch.setattr("market.services.provider_for", lambda account: CountingProvider())
    response = client.post(check_url(product), **HX)
    assert "Market check done: 0 new matches to review." in response.content.decode()


# --- Set price / Not now ---------------------------------------------------------------


def set_price_url(listing):
    return reverse("market_set_price", args=[listing.pk])


def dismiss_url(listing):
    return reverse("market_dismiss", args=[listing.pk])


def cheaper_setup(product, listing_price="150", competitor="130", channel_code="noon"):
    """A costed listing with one confirmed, cheaper competitor offer (a safe set-price)."""
    make_schedule(channel_code)
    make_cost(product, purchase="20")
    listing = make_listing(product, channel_code, price=listing_price)
    make_offer(product, price=competitor, status="confirmed")
    return listing


def test_set_price_uses_server_price(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    # A price in the body is ignored: the server uses the competitor price.
    response = client.post(set_price_url(listing), {"price": "1"}, **HX)
    assert response.status_code == 200
    listing.refresh_from_db()
    assert listing.price == Decimal("130.00")
    assert "Price set to 130.00 in Hamish." in response.content.decode()


def test_set_price_refused_when_squeezed(seller, product):
    client, _ = seller
    make_schedule("noon")
    make_cost(product, purchase="120")  # at 130 the profit is below the target margin
    listing = make_listing(product, "noon", price="150")
    make_offer(product, price="130", status="confirmed")
    response = client.post(set_price_url(listing), **HX)
    listing.refresh_from_db()
    assert listing.price == Decimal("150.00")
    assert "no safe price to suggest" in response.content.decode()


def test_set_price_refused_when_upper_bound(seller, product):
    client, _ = seller
    make_schedule("noon")  # no cost entered: profit is only "at most"
    listing = make_listing(product, "noon", price="150")
    make_offer(product, price="130", status="confirmed")
    response = client.post(set_price_url(listing), **HX)
    listing.refresh_from_db()
    assert listing.price == Decimal("150.00")
    assert "no safe price to suggest" in response.content.decode()


def test_set_price_salla_reminder(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    product.source = "salla"
    product.save()
    html = client.post(set_price_url(listing), **HX).content.decode()
    assert "nightly Salla sync will put the old price back" in html


def test_set_price_no_salla_reminder_for_manual_product(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    html = client.post(set_price_url(listing), **HX).content.decode()
    assert "Salla sync" not in html


def test_set_price_swaps_listings_oob(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    html = client.post(set_price_url(listing), **HX).content.decode()
    assert 'id="listings-section"' in html
    assert 'hx-swap-oob="true"' in html


def test_set_price_without_js_redirects(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    response = client.post(set_price_url(listing))
    assert response.status_code == 302
    listing.refresh_from_db()
    assert listing.price == Decimal("130.00")


def test_dismiss_hides_alert_until_cheaper(seller, product):
    from market.services import alert_is_active, listing_verdict
    client, _ = seller
    listing = cheaper_setup(product)
    assert alert_is_active(listing, listing_verdict(listing))
    client.post(dismiss_url(listing), **HX)
    assert not alert_is_active(listing, listing_verdict(listing))
    # A competitor who gets cheaper brings the alert back.
    make_offer(product, price="120", status="confirmed", url="https://noon.com/y")
    assert alert_is_active(listing, listing_verdict(listing))


def test_dismiss_does_nothing_without_an_alert(seller, product):
    from market.models import PriceAlertDismissal
    client, _ = seller
    make_schedule("noon")
    make_cost(product, purchase="20")
    listing = make_listing(product, "noon", price="100")
    make_offer(product, price="130", status="confirmed")  # we are the cheapest: no alert
    client.post(dismiss_url(listing), **HX)
    assert not PriceAlertDismissal.objects.for_account(product.account).exists()


def test_set_price_and_dismiss_get_not_allowed(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    assert client.get(set_price_url(listing)).status_code == 405
    assert client.get(dismiss_url(listing)).status_code == 405


def test_verdict_shows_set_price_and_not_now_buttons(seller, product):
    client, _ = seller
    listing = cheaper_setup(product)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert set_price_url(listing) in html
    assert dismiss_url(listing) in html


def _done_check(product, provider):
    return MarketCheck.objects.create(
        account=product.account, product=product, trigger="manual", status="done",
        started_at=timezone.now(), provider=provider)


def test_source_label_follows_last_check_provider(seller, product):
    """The configured provider here is fake, but the last check was a real search."""
    client, _ = seller
    _done_check(product, "gemini")
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "Google search" in html
    assert "Demo data" not in html


def test_pending_row_shows_seen_date(seller, product):
    client, _ = seller
    make_offer(product, status="pending")
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "seen" in html and "Yes" in html


def _verdict_html(**fields):
    from decimal import Decimal as D

    from django.template.loader import render_to_string

    from pricing.market import Verdict

    values = dict(kind="best", competitor_price=D("100"), profit=D("20"),
                  margin_pct=D("20"), headroom_price=None, headroom_gain=None,
                  upper_bound=False, can_set_price=False)
    values.update(fields)

    class L:
        price = D("90")
        pk = 1
        channel = type("C", (), {"display_name": "Noon"})()

    return render_to_string("partials/market_verdict.html", {
        "listing": L(), "verdict": Verdict(**values), "alert_active": False,
        "target_margin_pct": D("15"), "section_id": "market-1"})


def test_best_with_upper_bound_names_what_is_missing():
    assert "some fees or the cost are unknown" in _verdict_html(upper_bound=True)
    assert "some fees or the cost are unknown" not in _verdict_html(upper_bound=False)


def test_squeezed_without_margin_has_no_empty_percent():
    html = _verdict_html(kind="squeezed", competitor_price=None, margin_pct=None)
    assert 'money">%' not in html  # no empty "(%)"


def test_market_dates_have_no_bidi_marks_in_arabic():
    """Django's Arabic short date puts U+200F marks between the parts, which scrambles
    the date ("232026/11/") inside an LTR run; the market partials use "j M Y" in <bdi>."""
    from pathlib import Path

    for name in ("market_offer_row.html", "market_section.html"):
        text = Path("web/templates/partials", name).read_text(encoding="utf-8")
        assert "SHORT_DATE_FORMAT" not in text
        assert '<bdi>{{' in text
