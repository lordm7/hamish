"""Task 9: signed Salla webhooks. Salla is never called: a MockTransport serves fixtures."""

import hashlib
import hmac
import logging

import httpx
import pytest
from django.urls import resolve, reverse

from catalog.models import Product
from integrations.http import client
from integrations.models import OrderLine, StoreConnection, WebhookDelivery
from tests.factories import channel, make_account, make_user
from tests.integrations.orders_support import (
    FIXTURES,
    PII_VALUES,
    FakeSallaOrders,
    fixture,
    make_connection,
)

SECRET = "hook-secret"
URL = "/integrations/salla/webhook/"


@pytest.fixture(autouse=True)
def setup(settings, db, monkeypatch):
    settings.SALLA_WEBHOOK_SECRET = SECRET
    settings.SALLA_CLIENT_ID = "client-1"
    settings.SALLA_CLIENT_SECRET = "secret-1"
    channel("salla")
    fake = FakeSallaOrders()
    inner = fake.handler

    def handler(request):
        if request.url.path.startswith("/admin/v2/products/"):
            return httpx.Response(200, json=fixture("product_detail.json"))
        return inner(request)

    fake.handler = handler
    # The view builds its own client; point it at the fake Salla.
    monkeypatch.setattr("integrations.salla.client.allowlisted_client",
                        lambda: client(httpx.MockTransport(handler)))
    return fake


@pytest.fixture
def connection():
    return make_connection(make_account("Shop A", user=make_user("o@example.com")))


def body(name):
    return (FIXTURES / name).read_bytes()


def sign(raw, secret=SECRET):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def post(client_, name, signature=True):
    raw = body(name)
    headers = {"HTTP_X_SALLA_SIGNATURE": sign(raw)} if signature else {}
    return client_.post(URL, data=raw, content_type="application/json", **headers)


def test_bad_signature_401_and_nothing_written(client, connection):
    raw = body("webhook_order_created.json")
    bad = client.post(URL, data=raw, content_type="application/json",
                      HTTP_X_SALLA_SIGNATURE=sign(raw, "wrong"))
    missing = post(client, "webhook_order_created.json", signature=False)
    assert bad.status_code == missing.status_code == 401
    assert not OrderLine.objects.unscoped().exists()
    assert not WebhookDelivery.objects.exists()


def test_unknown_merchant_ignored(client):
    response = post(client, "webhook_order_created.json")
    assert response.status_code == 200
    assert response.content == b"ignored"
    assert WebhookDelivery.objects.get().status == "ignored"
    assert not OrderLine.objects.unscoped().exists()


def test_order_created_upserts_lines(client, connection):
    response = post(client, "webhook_order_created.json")
    assert response.status_code == 200
    assert response.content == b"processed"
    assert OrderLine.objects.unscoped().filter(external_order_id="5001").exists()
    assert WebhookDelivery.objects.get().status == "processed"


def test_duplicate_delivery_same_result(client, connection):
    first = post(client, "webhook_order_created.json")
    count = OrderLine.objects.unscoped().count()
    second = post(client, "webhook_order_created.json")
    assert first.content == second.content == b"processed"
    assert OrderLine.objects.unscoped().count() == count > 0


def test_updated_before_created_ok(client, connection):
    assert post(client, "webhook_order_updated.json").content == b"processed"
    assert post(client, "webhook_order_created.json").content == b"processed"
    assert OrderLine.objects.unscoped().filter(external_order_id="5001").count() == 2


def test_product_updated_syncs_product(client, connection):
    assert post(client, "webhook_product_updated.json").content == b"processed"
    assert Product.objects.unscoped().filter(source="salla", external_id="1001").exists()


def test_uninstalled_disconnects(client, connection):
    assert post(client, "webhook_app_uninstalled.json").content == b"processed"
    connection = StoreConnection.objects.unscoped().get(pk=connection.pk)
    assert connection.status == "disconnected"
    assert connection.access_token == "" and connection.refresh_token == ""


def test_failure_returns_500_and_logs_delivery_failed(client, connection, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("salla down")

    monkeypatch.setattr("integrations.salla.webhooks.upsert_order", boom)
    response = post(client, "webhook_order_created.json")
    assert response.status_code == 500
    delivery = WebhookDelivery.objects.get()
    assert delivery.status == "failed"
    assert "RuntimeError" in delivery.error


def test_delivery_log_has_no_payload(client, connection):
    post(client, "webhook_order_created.json")
    delivery = WebhookDelivery.objects.get()
    stored = " ".join(str(getattr(delivery, f.name)) for f in delivery._meta.fields)
    assert (delivery.event, delivery.merchant_id, delivery.resource_id) == (
        "order.created", "1234567", "5001")
    for value in PII_VALUES:
        assert value not in stored
    assert {f.name for f in delivery._meta.fields} == {
        "id", "provider", "event", "merchant_id", "resource_id", "received_at",
        "status", "error"}


def test_webhook_body_never_logged(client, connection, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    post(client, "webhook_order_created.json")
    monkeypatch.setattr("integrations.salla.webhooks.upsert_order",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Fahadzz 555123987")))
    post(client, "webhook_order_created.json")
    for value in PII_VALUES + ["reference_id", "Gate near"]:
        assert value not in caplog.text


def test_webhook_url_not_under_language_prefix():
    assert reverse("salla_webhook") == URL
    assert resolve(URL).url_name == "salla_webhook"


def test_non_ascii_signature_returns_401(client, connection):
    response = client.post(URL, data=body("webhook_order_created.json"),
                           content_type="application/json",
                           HTTP_X_SALLA_SIGNATURE="caf\u00e9\u00ff-\u0645")
    assert response.status_code == 401
    assert not WebhookDelivery.objects.exists()
