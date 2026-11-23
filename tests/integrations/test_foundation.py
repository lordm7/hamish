"""Integrations foundation: encrypted tokens, the allow-listed HTTP client, no customer data."""

import re
from pathlib import Path

import httpx
import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import connection

from config.settings import require_encryption_key
from integrations.http import HostNotAllowed, client
from integrations.models import OrderLine, StoreConnection
from tests.factories import make_account, make_user

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def account(db):
    return make_account("Shop A", user=make_user("a@example.com"))


def _connection(account, **fields):
    values = dict(
        account=account, provider="salla", merchant_id="m-1",
        access_token="plain-access-token", refresh_token="plain-refresh-token",
    )
    values.update(fields)
    return StoreConnection.objects.create(**values)


# --- Encrypted tokens ----------------------------------------------------------------------


def test_tokens_encrypted_in_db(account):
    conn = _connection(account)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT access_token, refresh_token FROM integrations_storeconnection WHERE id = %s",
            [conn.pk],
        )
        raw = cursor.fetchone()
    assert "plain-access-token" not in raw[0]
    assert "plain-refresh-token" not in raw[1]
    assert raw[0].startswith("gAAAA")  # a Fernet token


def test_tokens_round_trip(account):
    conn = _connection(account)
    fresh = StoreConnection.objects.for_account(account).get(pk=conn.pk)
    assert fresh.access_token == "plain-access-token"
    assert fresh.refresh_token == "plain-refresh-token"


def test_missing_key_when_not_debug_refuses():
    with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEY"):
        require_encryption_key(False, "")
    assert require_encryption_key(True, "") == ""  # DEBUG may run without one


def test_connection_scoped(two_accounts):
    a, b = two_accounts
    _connection(a, merchant_id="m-a")
    _connection(b, merchant_id="m-b")
    assert [c.merchant_id for c in StoreConnection.objects.for_account(a)] == ["m-a"]


# --- The allow-listed HTTP client ------------------------------------------------------------


def _recording_transport(calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    return httpx.MockTransport(handler)


def test_client_allows_salla_hosts():
    calls = []
    http = client(_recording_transport(calls))
    assert http.get("https://api.salla.dev/admin/v2/orders").status_code == 200
    assert http.get("https://accounts.salla.sa/oauth2/token").status_code == 200
    assert len(calls) == 2


def test_client_allows_gemini_host():
    calls = []
    http = client(_recording_transport(calls), timeout=30)
    url = "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent"
    assert http.post(url, json={}).status_code == 200
    assert len(calls) == 1


def test_client_refuses_other_host():
    calls = []
    with pytest.raises(HostNotAllowed):
        client(_recording_transport(calls)).get("https://example.com/")
    assert calls == []  # nothing was sent


def test_client_refuses_http_scheme():
    calls = []
    with pytest.raises(HostNotAllowed):
        client(_recording_transport(calls)).get("http://api.salla.dev/admin/v2/orders")
    assert calls == []


def test_only_http_module_imports_httpx():
    pattern = re.compile(r"^\s*(import httpx|from httpx\b)", re.MULTILINE)
    offenders = []
    for path in PROJECT_ROOT.rglob("*.py"):
        parts = path.relative_to(PROJECT_ROOT).parts
        if parts[0] in {".venv", "tests", "bin", "node_modules"} or ".venv" in parts:
            continue
        if path == PROJECT_ROOT / "integrations" / "http.py":
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            offenders.append(str(path.relative_to(PROJECT_ROOT)))
    assert offenders == []


# --- No customer data (PDPL) -----------------------------------------------------------------


def test_orderline_has_no_customer_fields():
    banned = re.compile(r"customer|name|email|mobile|phone|address|city|location")
    names = [f.name for f in OrderLine._meta.get_fields() if f.name not in {"product", "channel"}]
    assert [n for n in names if banned.search(n)] == []
