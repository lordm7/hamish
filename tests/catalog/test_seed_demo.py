"""The seed_demo command: two believable demo sellers for interviews and screenshots.

The statuses below are computed by the real engine (dashboard_rows), never forced, so
these tests also prove that the demo data tells the story we claim in the README.
"""

from collections import Counter
from datetime import timedelta
from io import StringIO

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Membership
from catalog.models import AccountFeeOverride, Channel, Listing, Product, ProductCost
from catalog.services import dashboard_rows
from integrations.models import OrderLine, StoreConnection
from integrations.services import actual_return_rate, sales_summary
from tests.factories import make_account, make_cost, make_listing, make_product, make_user

pytestmark = pytest.mark.django_db

DEMO_EMAILS = ["demo-electronics@hamish.local", "demo-home@hamish.local"]


@pytest.fixture(autouse=True)
def demo_password(monkeypatch, settings):
    """A known password and DEBUG on for every test (the rules have their own tests)."""
    monkeypatch.setenv("DEMO_PASSWORD", "a-demo-Pass-42")
    settings.DEBUG = True


def demo_account(email):
    return Membership.objects.select_related("account").get(user__email=email).account


def owned_counts(account):
    """How many rows of each seller-owned kind this account has."""
    return (
        Product.objects.for_account(account).count(),
        ProductCost.objects.for_account(account).count(),
        Listing.objects.for_account(account).count(),
        AccountFeeOverride.objects.for_account(account).count(),
    )


def test_seed_creates_two_accounts():
    call_command("seed_demo")
    assert Account.objects.count() == 2
    for email in DEMO_EMAILS:
        account = demo_account(email)
        products = Product.objects.for_account(account)
        assert 8 <= products.count() <= 12
        for product in products:
            assert product.name_en and product.name_ar  # both languages
        channels = {listing.channel.code for listing in Listing.objects.for_account(account)}
        assert len(channels) >= 3
    electronics = demo_account(DEMO_EMAILS[0])
    home = demo_account(DEMO_EMAILS[1])
    assert electronics.vat_registered is True
    assert home.vat_registered is False
    currencies = set(
        ProductCost.objects.for_account(electronics).values_list("currency", flat=True)
    )
    assert {"USD", "CNY"} <= currencies


def test_seed_has_loss_and_thin_listings():
    call_command("seed_demo")
    for email in DEMO_EMAILS:
        statuses = Counter(row.status for row in dashboard_rows(demo_account(email)))
        assert statuses["loss"] >= 2, (email, statuses)
        assert statuses["thin"] >= 2, (email, statuses)
        assert statuses["ok"] >= 2, (email, statuses)
        assert statuses["unknown"] >= 1, (email, statuses)
        assert statuses["nocost"] >= 1, (email, statuses)


def test_seed_is_idempotent():
    call_command("seed_demo")
    before = {email: owned_counts(demo_account(email)) for email in DEMO_EMAILS}
    call_command("seed_demo")
    after = {email: owned_counts(demo_account(email)) for email in DEMO_EMAILS}
    assert before == after
    assert get_user_model().objects.count() == 2
    assert Account.objects.count() == 2


def test_reset_recreates_demo_data_and_never_touches_other_accounts():
    other = make_account("Real Shop", user=make_user("real@example.com"))
    product = make_product(other, sku="REAL-1")
    make_cost(product, purchase="10")
    make_listing(product, channel_code="salla")
    call_command("seed_demo")
    electronics = demo_account(DEMO_EMAILS[0])
    seeded = owned_counts(electronics)
    # A change the seller made by hand (an extra product) disappears on --reset.
    make_product(electronics, sku="HAND-MADE", name_en="Added by hand")

    call_command("seed_demo", reset=True)

    assert owned_counts(electronics) == seeded
    assert not Product.objects.for_account(electronics).filter(sku="HAND-MADE").exists()
    assert owned_counts(other) == (1, 1, 1, 0)  # the other seller is untouched
    assert Account.objects.filter(pk=other.pk, name="Real Shop").exists()
    assert Membership.objects.filter(account=other, user__email="real@example.com").exists()
    assert get_user_model().objects.filter(email="real@example.com").exists()


def test_password_comes_from_env(client, settings):
    settings.DEBUG = False  # production-like: needs --force and DEMO_PASSWORD
    call_command("seed_demo", force=True)
    for email in DEMO_EMAILS:
        response = client.post(
            reverse("account_login"), {"login": email, "password": "a-demo-Pass-42"}
        )
        assert response.status_code == 302
        assert response.url == reverse("dashboard")
        client.logout()


def test_demo_emails_are_verified():
    call_command("seed_demo")
    for email in DEMO_EMAILS:
        assert EmailAddress.objects.filter(email=email, verified=True, primary=True).exists()


def test_default_password_only_in_debug(monkeypatch, settings, client):
    monkeypatch.delenv("DEMO_PASSWORD")
    settings.DEBUG = True
    call_command("seed_demo")
    assert client.login(username=DEMO_EMAILS[1], password="demo12345")


def test_no_password_outside_debug_is_refused(monkeypatch, settings):
    monkeypatch.delenv("DEMO_PASSWORD")
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        call_command("seed_demo", force=True)
    assert Account.objects.count() == 0  # nothing half-made


def test_debug_off_needs_force(settings):
    settings.DEBUG = False  # DEMO_PASSWORD is set by the fixture
    with pytest.raises(CommandError, match="--force"):
        call_command("seed_demo")
    assert Account.objects.count() == 0


def test_refuses_to_take_over_a_real_user_with_a_demo_email():
    """A real seller who signed up with a demo email keeps their login and their data."""
    user = make_user(DEMO_EMAILS[1])
    real = make_account("Nora's Home Shop", user=user)
    make_product(real, sku="NORA-1")
    old_password_hash = user.password

    with pytest.raises(CommandError, match="not a demo account"):
        call_command("seed_demo", reset=True)

    user.refresh_from_db()
    assert user.password == old_password_hash
    assert Product.objects.for_account(real).filter(sku="NORA-1").exists()
    assert Account.objects.count() == 1  # nothing was created for the other demo email


def test_refuses_a_user_found_only_by_email():
    """An allauth signup gets a generated username, so the email must be checked too."""
    user = get_user_model().objects.create_user(
        username="someone", email=DEMO_EMAILS[0], password="x-Strong-pass-9"
    )
    make_account("Someone's Shop", user=user)
    with pytest.raises(CommandError, match="not a demo account"):
        call_command("seed_demo")
    assert get_user_model().objects.count() == 1


def test_demo_has_salla_connection_and_sales():
    call_command("seed_demo")
    electronics = demo_account(DEMO_EMAILS[0])
    connection = StoreConnection.objects.for_account(electronics).get(provider="salla")
    assert connection.status == "active"
    assert connection.merchant_id.startswith("DEMO-") and connection.is_demo
    assert StoreConnection.objects.for_account(demo_account(DEMO_EMAILS[1])).count() == 0
    salla = Channel.objects.get(code="salla")
    charger = Product.objects.for_account(electronics).get(sku="ELC-CHG20")
    summary = sales_summary(electronics, charger, salla, timezone.localdate() - timedelta(days=30))
    assert summary.units > 0 and summary.avg_price_vat_incl is not None
    # Roughly 90 days of orders, a few refunded, and no customer data on any line.
    lines = OrderLine.objects.for_account(electronics)
    assert lines.filter(ordered_on__lte=timezone.localdate() - timedelta(days=80)).exists()
    assert lines.filter(refunded_quantity__gt=0).exists()
    # Idempotent: a second run (and --reset) keeps the same number of lines.
    count = lines.count()
    call_command("seed_demo")
    call_command("seed_demo", reset=True)
    assert OrderLine.objects.for_account(electronics).count() == count
    assert StoreConnection.objects.for_account(electronics).count() == 1


def test_demo_sync_command_skips_demo_connection(monkeypatch):
    """sync_stores (and sync_store itself) must never call Salla for the demo store."""
    call_command("seed_demo")

    def no_network(*args, **kwargs):
        raise AssertionError("the demo connection must not reach the network")

    monkeypatch.setattr("integrations.salla.sync.sync_products", no_network)
    monkeypatch.setattr("integrations.salla.sync.sync_orders", no_network)
    monkeypatch.setattr("integrations.management.commands.sync_stores.sync_store", no_network)
    out = StringIO()
    call_command("sync_stores", stdout=out)
    assert "Synced 0 connection(s), 0 failed." in out.getvalue()
    # The sync-now button and first sync call sync_store directly: it skips it too.
    from integrations.salla.sync import sync_store
    connection = StoreConnection.objects.unscoped().get(merchant_id="DEMO-0000")
    assert sync_store(connection) is None


def test_demo_actual_return_rate_shown_for_one_product():
    call_command("seed_demo")
    electronics = demo_account(DEMO_EMAILS[0])
    salla = Channel.objects.get(code="salla")
    today = timezone.localdate()
    products = Product.objects.for_account(electronics)
    measured = actual_return_rate(electronics, products.get(sku="ELC-CHG20"), salla, today)
    assert measured is not None and 0 < measured < 20
    # Too few sales to judge from: the seller's own rate stays in use.
    assert actual_return_rate(electronics, products.get(sku="ELC-EARB"), salla, today) is None
    assert actual_return_rate(electronics, products.get(sku="ELC-STND"), salla, today) is None


# --- Market check demo data (Plan 3) --------------------------------------------------


def market_verdicts(account):
    """Every listing's market verdict, computed by the real verdict rules."""
    from market.services import listing_verdict

    listings = Listing.objects.for_account(account).select_related("product", "account")
    return [listing_verdict(listing) for listing in listings]


def test_demo_has_every_market_verdict_and_pending_matches():
    from market.models import CompetitorOffer, MarketCheck, OfferPrice

    call_command("seed_demo")
    accounts = [demo_account(email) for email in DEMO_EMAILS]
    assert all(account.is_demo for account in accounts)

    verdicts = [v for account in accounts for v in market_verdicts(account)]
    kinds = {v.kind for v in verdicts}
    assert kinds == {"best", "cheaper", "squeezed", "losing", "nodata"}
    # At least one "best" shows the headroom suggestion (room to raise the price).
    assert any(v.kind == "best" and v.headroom_price for v in verdicts)

    pending = sum(
        CompetitorOffer.objects.for_account(a).filter(status="pending").count() for a in accounts
    )
    assert pending >= 2
    for account in accounts:
        offers = CompetitorOffer.objects.for_account(account)
        seeded = set(offers.values_list("product_id", flat=True))
        checks = MarketCheck.objects.for_account(account)
        # One successful (fake) check per seeded product, and a price row per offer.
        assert sorted(checks.values_list("product_id", flat=True)) == sorted(seeded)
        assert set(checks.values_list("status", "provider")) == {("done", "fake")}
        assert OfferPrice.objects.for_account(account).count() == offers.count()

    # Running again (and with --reset) refreshes the offers instead of piling them up.
    counts = [CompetitorOffer.objects.for_account(a).count() for a in accounts]
    call_command("seed_demo")
    call_command("seed_demo", reset=True)
    assert [CompetitorOffer.objects.for_account(a).count() for a in accounts] == counts
    assert [MarketCheck.objects.for_account(a).count() for a in accounts] == [
        len(set(CompetitorOffer.objects.for_account(a).values_list("product_id", flat=True)))
        for a in accounts
    ]


def test_seed_demo_never_calls_a_real_provider(monkeypatch):
    """Seeding writes the demo offers itself: no search provider (and no network) is used.

    We block every way to a search: the provider factory, run_check, both providers and
    the HTTP client.
    """

    def no_search(*args, **kwargs):
        raise AssertionError("seed_demo must not run a market search")

    monkeypatch.setattr("market.providers.provider_for", no_search)
    monkeypatch.setattr("market.services.provider_for", no_search)
    monkeypatch.setattr("market.services.run_check", no_search)
    monkeypatch.setattr("ai.fake.FakeOfferProvider.search", no_search)
    monkeypatch.setattr("ai.gemini.GeminiSearchProvider.search", no_search)
    monkeypatch.setattr("integrations.http.client", no_search)

    call_command("seed_demo")

    from market.models import CompetitorOffer

    assert CompetitorOffer.objects.for_account(demo_account(DEMO_EMAILS[0])).exists()
