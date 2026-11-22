"""Salla OAuth 2 (Custom Mode): authorize URL, code exchange, refresh, disconnect.

Salla refresh tokens are SINGLE-USE: once one is spent, the old one is dead. If two
requests refreshed at the same time, one would spend the token and the other would fail
and wrongly mark the shop "needs reconnecting". So `refresh_if_needed` locks the
connection row (select_for_update) inside a transaction: the second caller waits, then
sees the fresh token and does nothing. Both new tokens are saved before the lock is
released.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from integrations.http import client as allowlisted_client
from integrations.models import StoreConnection

AUTHORIZE_URL = "https://accounts.salla.sa/oauth2/auth"
TOKEN_URL = "https://accounts.salla.sa/oauth2/token"
USER_INFO_URL = "https://accounts.salla.sa/oauth2/user/info"
SCOPES = "offline_access products.read orders.read"
# Refresh when the access token has less than this left (it lasts 14 days).
REFRESH_MARGIN = timedelta(days=1)


class SallaAuthError(Exception):
    """Salla refused or failed a token / user-info request."""


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str
    expires_at: datetime
    scope: str


def authorize_url(state: str) -> str:
    """Where we send the seller to approve read-only access."""
    query = urlencode({
        "client_id": settings.SALLA_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": settings.SALLA_REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
    })
    return f"{AUTHORIZE_URL}?{query}"


def _token_set(payload: dict) -> TokenSet:
    try:
        return TokenSet(
            access_token=payload["access_token"],
            refresh_token=payload["refresh_token"],
            expires_at=timezone.now() + timedelta(seconds=int(payload["expires_in"])),
            scope=payload.get("scope", SCOPES),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise SallaAuthError("Unexpected token response from Salla.") from error


def _post_token(form: dict, http_client):
    data = {"client_id": settings.SALLA_CLIENT_ID,
            "client_secret": settings.SALLA_CLIENT_SECRET, **form}
    return http_client.post(TOKEN_URL, data=data)


def exchange_code(code: str, http=None) -> TokenSet:
    """Trade the one-time code from the callback for tokens."""
    http_client = http or allowlisted_client()
    response = _post_token({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.SALLA_REDIRECT_URI,
    }, http_client)
    if response.status_code != 200:
        raise SallaAuthError(f"Salla refused the code ({response.status_code}).")
    return _token_set(response.json())


def fetch_merchant(access_token: str, http=None) -> dict:
    """Who just connected: {"id", "name", "domain"} from GET oauth2/user/info."""
    http_client = http or allowlisted_client()
    response = http_client.get(USER_INFO_URL,
                               headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code != 200:
        raise SallaAuthError(f"Salla user info failed ({response.status_code}).")
    try:
        merchant = response.json()["data"]["merchant"]
        return {"id": str(merchant["id"]), "name": merchant.get("name", ""),
                "domain": merchant.get("domain", "")}
    except (KeyError, TypeError, ValueError) as error:
        raise SallaAuthError("Unexpected user info response from Salla.") from error


def merchant_taken_by_other(account, merchant_id: str) -> bool:
    """True when a DIFFERENT account already holds this Salla store (one store, one account).
    Deliberately looks across accounts, so it lives here and not in a view."""
    return (StoreConnection.objects.unscoped()
            .filter(provider="salla", merchant_id=merchant_id)
            .exclude(account=account).exists())


def save_tokens(connection: StoreConnection, tokens: TokenSet) -> None:
    connection.access_token = tokens.access_token
    connection.refresh_token = tokens.refresh_token
    connection.expires_at = tokens.expires_at
    connection.scopes = tokens.scope
    connection.status = "active"
    connection.last_error = ""


def refresh_if_needed(connection_id: int, http=None, force: bool = False) -> StoreConnection:
    """Return the connection with a token valid for at least a day, refreshing if needed.

    Safe to call from several workers at once (see the module docstring). On a 400/401
    the refresh token is dead: tokens are cleared and the status becomes "needs_reauth".
    `force=True` skips the expiry check (used after Salla answered 401 to a request).
    """
    with transaction.atomic():
        # Unscoped on purpose: this runs from background code with only an id.
        connection = StoreConnection.objects.unscoped().select_for_update().get(pk=connection_id)
        if connection.status != "active":
            return connection
        if (not force and connection.expires_at
                and connection.expires_at > timezone.now() + REFRESH_MARGIN):
            return connection  # another worker may have refreshed while we waited
        http_client = http or allowlisted_client()
        response = _post_token({"grant_type": "refresh_token",
                                "refresh_token": connection.refresh_token}, http_client)
        if response.status_code in (400, 401):
            connection.status = "needs_reauth"
            connection.access_token = ""
            connection.refresh_token = ""
            connection.expires_at = None
            connection.last_error = "Salla rejected the refresh token; reconnect the store."
            connection.save()
            return connection
        if response.status_code != 200:
            raise SallaAuthError(f"Salla token refresh failed ({response.status_code}).")
        save_tokens(connection, _token_set(response.json()))
        connection.save()
        return connection


def disconnect(connection: StoreConnection) -> None:
    """Forget the tokens. Synced products stay (source="salla" is kept for history)."""
    connection.access_token = ""
    connection.refresh_token = ""
    connection.expires_at = None
    connection.status = "disconnected"
    connection.save()
