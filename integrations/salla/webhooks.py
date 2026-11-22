"""Salla webhooks: verify the signature, then refresh the product or order that changed.

Salla POSTs a small JSON body ({"event", "merchant", "data"}). We never trust the body
for anything but the ids: the full order or product is fetched from the Salla API, so a
forged or stale payload cannot write data. The body itself is never stored or logged.
"""

import hashlib
import hmac
import logging

from catalog.models import Channel
from integrations.models import StoreConnection
from integrations.salla import oauth
from integrations.salla.client import SallaClient
from integrations.salla.sync import SyncResult, _sync_item, upsert_order

logger = logging.getLogger(__name__)


def verify_signature(body: bytes, header: str | None, secret: str) -> bool:
    """True when `header` is the hex HMAC-SHA256 of the raw body under our shared secret."""
    if not header or not secret:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    # Compare bytes: compare_digest raises TypeError on non-ASCII str. Django decodes
    # headers as latin-1, so encoding back with latin-1 restores the original bytes.
    try:
        return hmac.compare_digest(expected.encode(), header.strip().encode("latin-1"))
    except (TypeError, UnicodeEncodeError):
        return False


def handle(event: str, merchant_id: str, data: dict, http=None) -> str:
    """Act on one verified event. Returns "processed" or "ignored"; errors propagate
    (the view answers 500, so Salla retries)."""
    connection = (StoreConnection.objects.unscoped()
                  .filter(provider="salla", merchant_id=str(merchant_id)).first())
    if connection is None:
        return "ignored"
    if event == "app.uninstalled":
        oauth.disconnect(connection)
        return "processed"
    if connection.status != "active":
        return "ignored"
    resource_id = str((data or {}).get("id", ""))
    if not resource_id:
        return "ignored"
    if event.startswith("order."):
        # Fetch the full order (the webhook may carry customer data we must not keep).
        upsert_order(connection, SallaClient(connection, http=http).get_order(resource_id))
        return "processed"
    if event in ("product.created", "product.updated"):
        salla = SallaClient(connection, http=http)
        item = salla.get_product(resource_id)
        _sync_item(salla.connection, item, Channel.objects.get(code="salla"), SyncResult())
        return "processed"
    # app.store.authorize (Custom Mode, no token to exchange), product.deleted, etc.
    return "ignored"
