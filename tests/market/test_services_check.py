"""Running a market check: recording offers, limits, confirm / reject."""

from decimal import Decimal

import pytest
from django.utils import timezone

from ai.fake import FakeOfferProvider
from ai.offers import FoundOffer, SearchFailed, SearchResult
from ai.validation import platform_for
from integrations.models import StoreConnection
from market.models import (
    PLATFORM_CHOICES,
    CompetitorOffer,
    MarketCheck,
    OfferPrice,
    SearchBudgetDay,
)
from market.services import (
    BudgetExhausted,
    ManualLimitReached,
    MarketUnavailable,
    last_done_check,
    record_offers,
    run_check,
    set_offer_status,
)
from tests.factories import make_account, make_product


@pytest.fixture(autouse=True)
def _limits(settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 20
    settings.MARKET_MANUAL_PER_ACCOUNT_DAILY = 3


def offer(url="https://noon.com/x", price="100", store="Noon"):
    return FoundOffer(url=url, title="Kettle", store_name=store, price=Decimal(price))


class StubProvider:
    """A provider that returns canned offers (or raises) and counts its calls."""

    name = "stub"
    uses_budget = True

    def __init__(self, offers=(), error=None):
        self.offers = tuple(offers)
        self.error = error
        self.calls = 0

    def search(self, query):
        self.calls += 1
        if self.error:
            raise self.error
        return SearchResult(offers=self.offers, dropped=1, provider="stub", model="stub-1")


@pytest.fixture
def product(db):
    return make_product(make_account("Shop"))


def offers_of(product):
    return CompetitorOffer.objects.for_account(product.account).filter(product=product)


def test_check_refused_when_no_provider(product, settings):
    settings.MARKET_FAKE_FOR_REAL_ACCOUNTS = False  # production, no real provider
    with pytest.raises(MarketUnavailable):
        run_check(product, "weekly")
    assert not MarketCheck.objects.for_account(product.account).exists()
    assert not offers_of(product).exists()


def test_check_records_pending_offers_and_prices(product):
    found = [offer("https://noon.com/a", "10"), offer("https://amazon.sa/b", "20"),
             offer("https://x.salla.sa/c", "30")]
    check = run_check(product, "manual", StubProvider(found))
    assert check.status == "done"
    assert (check.kept, check.dropped, check.found) == (3, 1, 4)
    assert offers_of(product).filter(status="pending").count() == 3
    assert OfferPrice.objects.for_account(product.account).count() == 3
    assert {o.platform for o in offers_of(product)} == {"noon", "amazon_sa", "salla"}


def test_second_check_updates_price_and_history(product):
    run_check(product, "manual", StubProvider([offer(price="100")]))
    run_check(product, "weekly", StubProvider([offer(price="90")]))
    assert offers_of(product).count() == 1
    assert offers_of(product).get().latest_price == Decimal("90.00")
    assert OfferPrice.objects.for_account(product.account).count() == 2


def test_rejected_offer_stays_rejected(product):
    run_check(product, "manual", StubProvider([offer(price="100")]))
    before = offers_of(product).get()
    set_offer_status(before, "rejected")
    run_check(product, "weekly", StubProvider([offer(price="50")]))
    stored = offers_of(product).get()
    assert stored.status == "rejected"
    assert stored.latest_price == Decimal("100.00")
    assert stored.last_seen == before.last_seen
    assert OfferPrice.objects.for_account(product.account).count() == 1


def test_confirm_sets_status(product):
    run_check(product, "manual", StubProvider([offer()]))
    set_offer_status(offers_of(product).get(), "confirmed")
    assert offers_of(product).get().status == "confirmed"


def test_url_variants_merge(product):
    record_offers(product, [offer("https://noon.com/x")], timezone.now())
    record_offers(product, [offer("http://www.noon.com/x/?utm_a=1")], timezone.now())
    assert offers_of(product).count() == 1


def test_own_store_domain_skipped(product):
    StoreConnection.objects.create(
        account=product.account, provider="salla", merchant_id="M1",
        store_domain="myshop.salla.sa", status="active",
    )
    record_offers(
        product,
        [offer("https://www.myshop.salla.sa/p/1"), offer("https://noon.com/x")],
        timezone.now(),
    )
    assert [o.domain for o in offers_of(product)] == ["noon.com"]


def test_manual_limit_reached_raises_and_calls_nothing(product, settings):
    settings.MARKET_MANUAL_PER_ACCOUNT_DAILY = 1
    run_check(product, "manual", StubProvider([offer()]))
    stub = StubProvider([offer()])
    with pytest.raises(ManualLimitReached):
        run_check(product, "manual", stub)
    assert stub.calls == 0
    assert MarketCheck.objects.for_account(product.account).count() == 1


def test_budget_exhausted_manual_raises_weekly_skips(product, settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 0
    stub = StubProvider([offer()])
    with pytest.raises(BudgetExhausted):
        run_check(product, "manual", stub)
    check = run_check(product, "weekly", stub)
    assert check.status == "skipped_budget"
    assert stub.calls == 0


def test_fake_provider_does_not_spend_budget(product, settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 0
    check = run_check(product, "manual", FakeOfferProvider())
    assert check.status == "done"
    assert not SearchBudgetDay.objects.filter(used__gt=0).exists()


def test_search_failed_saves_failed_check(product):
    stub = StubProvider(error=SearchFailed("timeout"))
    check = run_check(product, "manual", stub)
    assert (check.status, check.error_code) == ("failed", "timeout")
    assert SearchBudgetDay.objects.get(day=timezone.localdate()).used == 1


def test_last_done_check(product):
    assert last_done_check(product) is None
    run_check(product, "manual", StubProvider(error=SearchFailed("timeout")))
    assert last_done_check(product) is None
    done = run_check(product, "manual", StubProvider([offer()]))
    assert last_done_check(product) == done


def test_platform_for_values_are_valid_choices():
    """Drift guard: every platform ai.validation can return is a model choice."""
    keys = {key for key, _ in PLATFORM_CHOICES}
    domains = ["amazon.sa", "noon.com", "a.salla.sa", "a.zid.store", "a.myshopify.com",
               "instagram.com", "tiktok.com", "other.example"]
    assert {platform_for(d) for d in domains} <= keys


def test_confirmed_offer_reappearing_keeps_status_and_updates_price(product):
    run_check(product, "manual", StubProvider([offer(price="100")]))
    set_offer_status(offers_of(product).get(), "confirmed")
    run_check(product, "weekly", StubProvider([offer(price="80")]))
    stored = offers_of(product).get()
    assert (stored.status, stored.latest_price) == ("confirmed", Decimal("80.00"))


def test_url_variants_in_one_batch_give_one_price_row(product):
    stored = record_offers(
        product,
        [offer("https://noon.com/x"), offer("http://www.noon.com/x/?utm_a=1")],
        timezone.now(),
    )
    assert stored == 1
    assert OfferPrice.objects.for_account(product.account).count() == 1


def test_skipped_offers_count_as_dropped(product):
    StoreConnection.objects.create(
        account=product.account, provider="salla", merchant_id="M1",
        store_domain="myshop.salla.sa", status="active",
    )
    found = [offer("https://myshop.salla.sa/p/1"), offer("https://noon.com/x")]
    check = run_check(product, "manual", StubProvider(found))
    assert (check.kept, check.dropped, check.found) == (1, 2, 3)  # stub reports 1 dropped


def test_demo_account_uses_fake_provider_without_budget(db, settings):
    settings.MARKET_SEARCH_DAILY_LIMIT = 0
    account = make_account("Demo")
    account.is_demo = True
    account.save()
    check = run_check(make_product(account), "manual")
    assert (check.status, check.provider) == ("done", "fake")


def _salla_store(product, domain):
    StoreConnection.objects.create(
        account=product.account, provider="salla", merchant_id="M2",
        store_domain=domain, status="active",
    )


def test_own_store_domain_with_scheme_skipped(product):
    """Real Salla data stores the domain WITH its scheme (user_info.json)."""
    _salla_store(product, "https://demo-store.salla.sa")
    record_offers(
        product,
        [offer("https://demo-store.salla.sa/p/1"), offer("https://noon.com/x")],
        timezone.now(),
    )
    assert [o.domain for o in offers_of(product)] == ["noon.com"]


def test_path_style_salla_store_does_not_exclude_other_salla_offers(product):
    _salla_store(product, "https://salla.sa/mystore")
    record_offers(product, [offer("https://other.salla.sa/p/1")], timezone.now())
    assert [o.domain for o in offers_of(product)] == ["other.salla.sa"]
