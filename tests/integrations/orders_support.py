"""Shared helpers for the Salla order tests: a fake Salla that serves order fixtures."""

import json
from datetime import timedelta
from pathlib import Path

import httpx
from django.utils import timezone

from integrations.http import client
from integrations.models import StoreConnection

FIXTURES = Path(__file__).parent / "fixtures" / "salla"
START = "2026-11-01"

# What the fixtures' customers look like: none of this may ever reach the database or logs.
PII_VALUES = ["Fahadzz", "Alotaibizz", "555123987", "966555123987", "fahadzz@pii-example.test",
              "Buraydahzz", "Prince Sultanzz Road", "Nourazz", "500777111", "Tabukzz",
              "Gate near the mosque", "call Fahadzz"]


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeSallaOrders:
    """Serves GET /orders (one page) and GET /orders/<id> from the fixtures."""

    def __init__(self):
        self.details = {
            "5001": fixture("order_detail_full_pii.json")["data"],
            "5002": fixture("order_refunded.json")["data"],
        }
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return httpx.Response(200, json=fixture("token.json"))
        self.requests.append(request)
        if request.url.path == "/admin/v2/orders":
            return httpx.Response(200, json=fixture("orders_page1.json"))
        if request.url.path.startswith("/admin/v2/orders/"):
            order = self.details.get(request.url.path.rsplit("/", 1)[1])
            if order:
                return httpx.Response(200, json={"data": order})
        return httpx.Response(404)

    def http(self):
        return client(httpx.MockTransport(self.handler))


def make_connection(account, merchant_id="1234567", **fields):
    values = dict(
        account=account, provider="salla", merchant_id=merchant_id, store_name="Demo Store",
        access_token="old-access", refresh_token="old-refresh",
        expires_at=timezone.now() + timedelta(days=10),
    )
    values.update(fields)
    return StoreConnection.objects.unscoped().create(**values)
