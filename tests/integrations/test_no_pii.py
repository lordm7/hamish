"""Task 8 privacy tests: no end-customer data is stored or logged, anywhere."""

import logging
from datetime import date

import pytest
from django.db import connection as db

from integrations.models import OrderLine
from integrations.salla.pii import strip_order
from integrations.salla.sync import sync_orders
from tests.factories import make_account, make_product, make_user
from tests.integrations.orders_support import (
    PII_VALUES,
    START,
    FakeSallaOrders,
    fixture,
    make_connection,
)


@pytest.fixture(autouse=True)
def salla_settings(settings):
    settings.SALLA_CLIENT_ID = "client-1"
    settings.SALLA_CLIENT_SECRET = "secret-1"


@pytest.fixture
def account(db):
    return make_account("Shop A", user=make_user("owner@example.com"))


@pytest.fixture
def synced(account, monkeypatch):
    make_product(account, sku="KET-1", source="salla", external_id="1001")
    make_product(account, sku="MUG-1", name_en="Mug", source="salla", external_id="1002")
    fake = FakeSallaOrders()
    monkeypatch.setattr("integrations.salla.oauth.allowlisted_client", fake.http)
    return make_connection(account), fake


def test_strip_order_drops_every_customer_field():
    stripped = strip_order(fixture("order_detail_full_pii.json")["data"])
    assert set(stripped) == {"id", "date", "status", "items", "cod_fee"}
    assert set(stripped["items"][0]) == {"id", "product_id", "sku", "quantity",
                                         "price_ex_tax", "discount"}
    assert stripped["id"] == "5001"
    assert stripped["date"] == "2026-11-10"
    assert stripped["status"] == "completed"
    assert stripped["cod_fee"] == "10"
    assert [i["product_id"] for i in stripped["items"]] == ["1001", "1002"]
    text = repr(stripped)
    for value in PII_VALUES:
        assert value not in text


def _scan_every_column(value):
    """Every table, every column (cast to text): the (table, column) pairs containing it."""
    hits = []
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type <> 'bytea'")
        for table, column in cursor.fetchall():
            cursor.execute(
                f'SELECT count(*) FROM "{table}" WHERE "{column}"::text ILIKE %s',
                [f"%{value}%"])
            if cursor.fetchone()[0]:
                hits.append((table, column))
    return hits


def test_no_pii_persisted_anywhere(account, synced):
    connection, fake = synced
    sync_orders(connection, since=date.fromisoformat(START), http=fake.http())
    assert OrderLine.objects.for_account(account).count() == 3  # not a vacuous pass
    assert _scan_every_column("Demo Store")  # the scanner does find stored text
    for value in PII_VALUES:
        assert _scan_every_column(value) == [], value


def test_no_pii_in_logs(account, synced, caplog):
    connection, fake = synced
    caplog.set_level(logging.DEBUG)
    sync_orders(connection, since=date.fromisoformat(START), http=fake.http())
    assert caplog.text  # something was logged at DEBUG (httpx request lines)
    for value in PII_VALUES:
        assert value not in caplog.text
