"""Task 6: Salla OAuth (connect, callback, single-use refresh under a lock, disconnect).

Salla is never called for real: an httpx.MockTransport answers with recorded-style JSON
from tests/integrations/fixtures/salla/.
"""

import json
import threading
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from django.db import connection as db_connection
from django.urls import reverse
from django.utils import timezone

from integrations.http import client
from integrations.models import StoreConnection
from integrations.salla import oauth
from tests.factories import make_account, make_product, make_user

FIXTURES = Path(__file__).parent / "fixtures" / "salla"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def salla_settings(settings):
    settings.SALLA_CLIENT_ID = "client-1"
    settings.SALLA_CLIENT_SECRET = "secret-1"
    settings.SALLA_REDIRECT_URI = "https://hamish.example/en/integrations/salla/callback/"


class FakeSalla:
    """A mock Salla: counts token POSTs and serves the fixtures."""

    def __init__(self, token_status=200):
        self.token_posts = []
        self.token_status = token_status

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            self.token_posts.append(dict(parse_qs(request.content.decode())))
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            return httpx.Response(200, json=fixture("token.json"))
        if request.url.path == "/oauth2/user/info":
            return httpx.Response(200, json=fixture("user_info.json"))
        return httpx.Response(404)

    def http(self):
        return client(httpx.MockTransport(self.handler))


@pytest.fixture
def fake_salla(monkeypatch):
    fake = FakeSalla()
    monkeypatch.setattr(oauth, "allowlisted_client", fake.http)
    return fake


@pytest.fixture
def seller(client, db):
    user = make_user("owner@example.com")
    account = make_account("Shop A", user=user)
    client.force_login(user)
    return client, account


def make_connection(account, **fields):
    values = dict(
        account=account, provider="salla", merchant_id="1234567", store_name="Demo Store",
        access_token="old-access", refresh_token="old-refresh",
        expires_at=timezone.now() + timedelta(days=10),
    )
    values.update(fields)
    return StoreConnection.objects.unscoped().create(**values)


def start_flow(web_client):
    """Visit connect/ and return the state it stored."""
    response = web_client.get(reverse("salla_connect"))
    return parse_qs(urlparse(response["Location"]).query)["state"][0]


# --- Connect --------------------------------------------------------------------------------


def test_connect_redirects_with_state_and_scopes(seller):
    web_client, _account = seller
    response = web_client.get(reverse("salla_connect"))
    assert response.status_code == 302
    url = urlparse(response["Location"])
    assert (url.scheme, url.netloc, url.path) == ("https", "accounts.salla.sa", "/oauth2/auth")
    query = parse_qs(url.query)
    assert query["client_id"] == ["client-1"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["offline_access products.read orders.read"]
    assert query["redirect_uri"] == ["https://hamish.example/en/integrations/salla/callback/"]
    assert query["state"] == [web_client.session["salla_oauth_state"]]


# --- Callback -------------------------------------------------------------------------------


def test_callback_rejects_bad_or_reused_state(seller, fake_salla):
    web_client, _account = seller
    state = start_flow(web_client)
    bad = web_client.get(reverse("salla_callback"), {"code": "c", "state": "wrong"})
    assert bad.status_code == 302
    assert StoreConnection.objects.unscoped().count() == 0
    assert fake_salla.token_posts == []

    # The bad attempt used up the stored state too (one-time), so even the right value fails.
    again = web_client.get(reverse("salla_callback"), {"code": "c", "state": state})
    assert again.status_code == 302
    assert StoreConnection.objects.unscoped().count() == 0

    # A good flow works once; replaying the same callback does nothing new.
    state = start_flow(web_client)
    web_client.get(reverse("salla_callback"), {"code": "c", "state": state})
    assert StoreConnection.objects.unscoped().count() == 1
    assert len(fake_salla.token_posts) == 1
    web_client.get(reverse("salla_callback"), {"code": "c", "state": state})
    assert len(fake_salla.token_posts) == 1


def test_callback_creates_connection_encrypted(seller, fake_salla):
    web_client, account = seller
    state = start_flow(web_client)
    response = web_client.get(reverse("salla_callback"), {"code": "abc", "state": state})
    assert response["Location"] == reverse("settings")
    conn = StoreConnection.objects.for_account(account).get()
    assert (conn.merchant_id, conn.store_name) == ("1234567", "Demo Store")
    assert conn.store_domain == "https://demo-store.salla.sa"
    assert conn.access_token == "new-access-token"
    assert conn.refresh_token == "new-refresh-token"
    assert conn.status == "active"
    assert conn.expires_at > timezone.now() + timedelta(days=13)
    form = fake_salla.token_posts[0]
    assert form["grant_type"] == ["authorization_code"]
    assert form["code"] == ["abc"]
    with db_connection.cursor() as cursor:
        cursor.execute("SELECT access_token FROM integrations_storeconnection")
        assert "new-access-token" not in cursor.fetchone()[0]


def test_callback_refuses_merchant_owned_by_other_account(seller, fake_salla):
    web_client, account = seller
    other = make_account("Shop B", user=make_user("b@example.com"))
    make_connection(other)  # same merchant id 1234567
    state = start_flow(web_client)
    web_client.get(reverse("salla_callback"), {"code": "abc", "state": state})
    assert not StoreConnection.objects.for_account(account).exists()
    assert StoreConnection.objects.unscoped().get().account == other


# --- Refresh --------------------------------------------------------------------------------


def test_refresh_skips_when_fresh(account_conn, fake_salla):
    conn = oauth.refresh_if_needed(account_conn.pk, http=fake_salla.http())
    assert fake_salla.token_posts == []
    assert conn.access_token == "old-access"


@pytest.fixture
def account_conn(db):
    return make_connection(make_account("Shop A", user=make_user("a@example.com")))


def test_refresh_saves_both_tokens(account_conn, fake_salla):
    StoreConnection.objects.unscoped().filter(pk=account_conn.pk).update(
        expires_at=timezone.now() + timedelta(hours=2))
    conn = oauth.refresh_if_needed(account_conn.pk, http=fake_salla.http())
    assert fake_salla.token_posts[0]["grant_type"] == ["refresh_token"]
    assert fake_salla.token_posts[0]["refresh_token"] == ["old-refresh"]
    fresh = StoreConnection.objects.unscoped().get(pk=conn.pk)
    assert fresh.access_token == "new-access-token"
    assert fresh.refresh_token == "new-refresh-token"
    assert fresh.expires_at > timezone.now() + timedelta(days=13)
    assert fresh.status == "active"


@pytest.mark.parametrize("status", [400, 401])
def test_refresh_failure_marks_needs_reauth(account_conn, status):
    StoreConnection.objects.unscoped().filter(pk=account_conn.pk).update(
        expires_at=timezone.now() - timedelta(days=1))
    fake = FakeSalla(token_status=status)
    conn = oauth.refresh_if_needed(account_conn.pk, http=fake.http())
    fresh = StoreConnection.objects.unscoped().get(pk=conn.pk)
    assert fresh.status == "needs_reauth"
    assert fresh.access_token == "" and fresh.refresh_token == ""


@pytest.mark.django_db(transaction=True)
def test_concurrent_refresh_calls_salla_once():
    """Refresh tokens are single-use: two simultaneous refreshes must spend it only once."""
    conn = make_connection(make_account("Shop A", user=make_user("a@example.com")),
                           expires_at=timezone.now() + timedelta(hours=1))
    fake = FakeSalla()
    barrier = threading.Barrier(2)
    errors = []

    def worker():
        try:
            barrier.wait()
            oauth.refresh_if_needed(conn.pk, http=fake.http())
        except Exception as error:  # reported on the main thread
            errors.append(error)
        finally:
            db_connection.close()  # each thread has its own connection

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(fake.token_posts) == 1
    assert StoreConnection.objects.unscoped().get(pk=conn.pk).refresh_token == "new-refresh-token"


# --- Disconnect -----------------------------------------------------------------------------


def test_disconnect_clears_tokens_keeps_products(seller):
    web_client, account = seller
    conn = make_connection(account)
    product = make_product(account, source="salla", external_id="p-1")
    response = web_client.post(reverse("salla_disconnect"))
    assert response["Location"] == reverse("settings")
    conn.refresh_from_db()
    assert conn.status == "disconnected"
    assert conn.access_token == "" and conn.refresh_token == ""
    product.refresh_from_db()
    assert product.source == "salla"


# --- Access control and the settings card ---------------------------------------------------


def test_connect_views_owner_only_and_login_required(client, db):
    for name in ("salla_connect", "salla_callback"):
        response = client.get(reverse(name))
        assert response.status_code == 302 and "/login/" in response["Location"]
    assert client.post(reverse("salla_disconnect")).status_code == 302

    # A logged-in member who is not an owner gets 403.
    member = make_user("member@example.com")
    make_account("Shop M", user=member, role="member")
    client.force_login(member)
    assert client.get(reverse("salla_connect")).status_code == 403
    assert client.get(reverse("salla_callback")).status_code == 403
    assert client.post(reverse("salla_disconnect")).status_code == 403


def test_settings_card_states(seller):
    web_client, account = seller
    page = web_client.get(reverse("settings")).content.decode()
    assert "Your stores" in page
    assert reverse("salla_connect") in page  # not connected: a Connect button

    conn = make_connection(account, last_sync_at=timezone.now())
    page = web_client.get(reverse("settings")).content.decode()
    assert "Demo Store" in page and "Last synced" in page
    assert reverse("salla_disconnect") in page

    conn.status = "needs_reauth"
    conn.save()
    page = web_client.get(reverse("settings")).content.decode()
    assert "Reconnect Salla" in page and "expired" in page
