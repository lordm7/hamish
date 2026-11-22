"""Task 8: Salla orders -> non-PII order lines -> sales figures and the actual return rate.

Salla is never called for real: an httpx.MockTransport serves the fixtures.
"""

import ast
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone

from catalog.services import listing_breakdown
from integrations.models import OrderLine
from integrations.salla.sync import sync_orders, upsert_order
from integrations.services import (
    MIN_UNITS_FOR_ACTUAL_RETURN_RATE,
    actual_return_rate,
    sales_summary,
)
from pricing.engine import CostInputs, FeeRule, ListingInputs, breakdown
from tests.factories import channel, make_account, make_cost, make_listing, make_product, make_user
from tests.integrations.orders_support import START, FakeSallaOrders, fixture, make_connection

SINCE = date.fromisoformat(START)


@pytest.fixture(autouse=True)
def salla_settings(settings):
    settings.SALLA_CLIENT_ID = "client-1"
    settings.SALLA_CLIENT_SECRET = "secret-1"


@pytest.fixture
def account(db):
    return make_account("Shop A", user=make_user("owner@example.com"))


@pytest.fixture
def products(account):
    kettle = make_product(account, sku="KET-1", source="salla", external_id="1001")
    mug = make_product(account, sku="MUG-1", name_en="Mug", source="salla", external_id="1002")
    return kettle, mug


@pytest.fixture
def salla(db):
    return channel("salla")


def lines(account):
    return OrderLine.objects.for_account(account)


def test_upsert_order_idempotent(account, products):
    connection = make_connection(account)
    order = fixture("order_detail_full_pii.json")["data"]
    assert upsert_order(connection, order) == 2
    assert upsert_order(connection, order) == 2
    assert lines(account).count() == 2
    kettle_line = lines(account).get(external_item_id="9001")
    assert kettle_line.product == products[0]
    assert (kettle_line.quantity, kettle_line.unit_price_ex_vat) == (2, D("100.00"))
    assert (kettle_line.unit_discount_ex_vat, kettle_line.cod_fee_share) == (D("5.00"), D("5.00"))
    assert kettle_line.ordered_on == date(2026, 11, 10)


def test_unknown_product_is_kept_unlinked_then_linked_on_resync(account):
    connection = make_connection(account)
    order = fixture("order_detail_full_pii.json")["data"]
    upsert_order(connection, order)
    assert lines(account).filter(product__isnull=True).count() == 2
    kettle = make_product(account, sku="KET-1", source="salla", external_id="1001")
    upsert_order(connection, order)
    assert lines(account).get(external_item_id="9001").product == kettle


def test_order_updated_to_cancelled_removes_units(account, products, salla):
    connection = make_connection(account)
    order = fixture("order_detail_full_pii.json")["data"]
    upsert_order(connection, order)
    assert sales_summary(account, products[0], salla, SINCE).units == 2
    order["status"] = {"slug": "canceled"}
    upsert_order(connection, order)
    assert sales_summary(account, products[0], salla, SINCE).units == 0
    assert lines(account).count() == 2


def test_refund_counts_once(account, products, salla):
    connection = make_connection(account)
    refunded = fixture("order_refunded.json")["data"]
    upsert_order(connection, refunded)
    upsert_order(connection, refunded)
    summary = sales_summary(account, products[0], salla, SINCE)
    assert (summary.units, summary.refunded_units) == (1, 1)


def test_sales_summary_scoped_and_correct(account, products, salla):
    kettle, mug = products
    connection = make_connection(account)
    upsert_order(connection, fixture("order_detail_full_pii.json")["data"])
    upsert_order(connection, fixture("order_refunded.json")["data"])
    # Another seller sells the same Salla product ids; it must not leak into A's numbers.
    other = make_account("Shop B", user=make_user("b@example.com"))
    make_product(other, sku="KET-1", source="salla", external_id="1001")
    upsert_order(make_connection(other, merchant_id="999"),
                 fixture("order_detail_full_pii.json")["data"])

    # Kettle: order 5001 line = 2 units at (100 - 5 discount) = 190.00; order 5002 = 1 unit,
    # fully refunded = 0.00. Units 3, refunded 1, revenue 190.00, kept units 2.
    summary = sales_summary(account, kettle, salla, SINCE)
    assert (summary.units, summary.refunded_units, summary.orders) == (3, 1, 2)
    assert summary.revenue_ex_vat == D("190.00")
    assert summary.avg_price_vat_incl == D("109.25")  # 190 / 2 kept units * 1.15
    # Mug: 1 unit at 60.00 -> 69.00 with VAT.
    mug_summary = sales_summary(account, mug, salla, SINCE)
    assert (mug_summary.units, mug_summary.revenue_ex_vat, mug_summary.avg_price_vat_incl,
            mug_summary.orders) == (1, D("60.00"), D("69.00"), 1)
    # A date after the orders: nothing.
    later = sales_summary(account, kettle, salla, date(2026, 12, 1))
    assert (later.units, later.avg_price_vat_incl) == (0, None)


def _add_units(account, product, units, refunded=0, days_ago=10):
    OrderLine.objects.create(
        account=account, provider="salla", external_order_id=f"o{lines(account).count()}",
        external_item_id="1", product=product, channel=channel("salla"),
        ordered_on=timezone.localdate() - timedelta(days=days_ago),
        status="refunded" if refunded == units else "completed", quantity=units,
        refunded_quantity=refunded, unit_price_ex_vat=D("100"))


def test_actual_return_rate_needs_20_units(account, products, salla):
    kettle = products[0]
    today = timezone.localdate()
    _add_units(account, kettle, 19, refunded=0)
    assert MIN_UNITS_FOR_ACTUAL_RETURN_RATE == 20
    assert actual_return_rate(account, kettle, salla, today) is None
    _add_units(account, kettle, 1, refunded=1)  # 20 units, 1 refunded
    assert actual_return_rate(account, kettle, salla, today) == D("5.00")
    _add_units(account, kettle, 50, refunded=0, days_ago=120)  # outside the 90-day window
    assert actual_return_rate(account, kettle, salla, today) == D("5.00")


def test_breakdown_uses_actual_return_rate_with_actual_source(account, products):
    kettle = products[0]
    make_cost(kettle, purchase="40")
    kettle.cost_per_return = D("20")
    kettle.return_rate_pct = D("1")  # the seller's own guess
    kettle.save()
    listing = make_listing(kettle, "salla", price="115")
    _add_units(account, kettle, 15)
    assert listing_breakdown(listing).fee_sources["returns"] == "seller"
    assert listing_breakdown(listing).returns_cost == D("0.20")
    _add_units(account, kettle, 5, refunded=5)  # 20 units, 5 refunded = 25%
    result = listing_breakdown(listing)
    assert result.fee_sources["returns"] == "actual"
    assert result.returns_cost == D("5.00")  # 25% x 20 SAR


def test_engine_returns_source_default_seller_keeps_worked_examples():
    def worked(**extra):
        listing = ListingInputs(
            price=D("99"), weight_g=None, longest_cm=None, fulfilment_fee_override=D("12"),
            own_shipping=D("0"), **extra)
        fees = FeeRule(referral_pct=D("0.15"), min_referral_fee=D("0"), fixed_fee=D("0"),
                       payment_pct=D("0"), bands=(), verified_on=None, complete=True)
        costs = CostInputs(D("40"), D("5"), D("3"), D("2"), D("0"), False)
        return breakdown(listing, costs, fees, vat_registered=True)

    assert worked().profit == D("9.24")
    assert worked().fee_sources["returns"] == "seller"
    ads = worked(ad_cost_per_unit=D("5"), return_rate_pct=D("8"), cost_per_return=D("25"))
    assert ads.profit == D("2.24")
    assert worked(returns_source="actual").fee_sources["returns"] == "actual"
    assert worked(returns_source="actual").profit == D("9.24")


def test_sync_stores_command_isolates_failures(account, products, monkeypatch):
    fake = FakeSallaOrders()
    monkeypatch.setattr("integrations.salla.oauth.allowlisted_client", fake.http)
    good = make_connection(account)
    other = make_account("Shop B", user=make_user("b@example.com"))
    bad = make_connection(other, merchant_id="42")  # this seller's store always fails

    def fake_sync(connection, http=None, sleeper=None):
        if connection.pk == bad.pk:
            raise RuntimeError("Salla is down")
        sync_orders(connection, since=SINCE, http=fake.http())

    monkeypatch.setattr("integrations.management.commands.sync_stores.sync_store", fake_sync)
    call_command("sync_stores")
    assert lines(account).count() == 3
    good.refresh_from_db()
    bad.refresh_from_db()
    assert good.last_error == "" and good.last_sync_at is not None
    assert "Salla is down" in bad.last_error
    # --account limits the run to one seller.
    lines(account).delete()
    call_command("sync_stores", account=other.pk)
    assert lines(account).count() == 0


def test_no_cross_account_aggregate():
    """Every aggregate()/annotate() in integrations/ sits in a function that uses for_account."""
    root = Path(__file__).resolve().parents[2] / "integrations"
    found = 0
    for path in root.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)]
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("aggregate", "annotate")):
                found += 1
                inside = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
                assert inside and "for_account" in ast.unparse(inside[-1]), (
                    f"{path.name}:{node.lineno} is not account-scoped")
    assert found >= 1
