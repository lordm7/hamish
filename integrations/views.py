"""Salla connection views (thin: the logic lives in integrations/salla/oauth.py).

    GET  integrations/salla/connect/     remember a random state, send the seller to Salla
    GET  integrations/salla/callback/    Salla sends the seller back with ?code=&state=
    POST integrations/salla/disconnect/  forget the tokens (products stay)

Owner-only: only the account owner may connect or disconnect a shop.
"""

import json
import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.mixins import AccountRequiredMixin
from integrations.models import StoreConnection, WebhookDelivery
from integrations.salla import oauth
from integrations.salla.sync import run_first_sync
from integrations.salla.webhooks import handle, verify_signature
from web.views.settings import owner_only

logger = logging.getLogger(__name__)
STATE_SESSION_KEY = "salla_oauth_state"


class SallaConnectView(AccountRequiredMixin, View):
    def get(self, request):
        owner_only(request)
        state = secrets.token_urlsafe(32)
        request.session[STATE_SESSION_KEY] = state
        return redirect(oauth.authorize_url(state))


class SallaCallbackView(AccountRequiredMixin, View):
    def get(self, request):
        owner_only(request)
        # One-time: pop removes it, so a replayed callback fails.
        expected = request.session.pop(STATE_SESSION_KEY, None)
        given = request.GET.get("state", "")
        code = request.GET.get("code", "")
        if not expected or not secrets.compare_digest(expected, given) or not code:
            messages.error(request, _("The Salla connection could not be verified. "
                                      "Please try connecting again."))
            return redirect("settings")
        try:
            tokens = oauth.exchange_code(code)
            merchant = oauth.fetch_merchant(tokens.access_token)
        except oauth.SallaAuthError:
            messages.error(request, _("Salla did not accept the connection. "
                                      "Please try again."))
            return redirect("settings")
        connection = self.save_connection(request.account, merchant, tokens)
        if connection is None:
            messages.error(request, _("This Salla store is already connected to another "
                                      "Hamish account."))
            return redirect("settings")
        run_first_sync(connection)
        messages.success(request, _("Connected to %(store)s.")
                         % {"store": connection.store_name or connection.merchant_id})
        return redirect("settings")

    @staticmethod
    def save_connection(account, merchant, tokens):
        """Create or update this account's Salla connection; None if another account
        already holds the merchant."""
        if oauth.merchant_taken_by_other(account, merchant["id"]):
            return None
        connection = (StoreConnection.objects.for_account(account).filter(provider="salla")
                      .first() or StoreConnection(account=account, provider="salla"))
        connection.merchant_id = merchant["id"]
        connection.store_name = merchant["name"]
        connection.store_domain = merchant["domain"]
        oauth.save_tokens(connection, tokens)
        try:
            with transaction.atomic():
                connection.save()
        except IntegrityError:  # lost a race with another account claiming the same store
            return None
        return connection


class SallaDisconnectView(AccountRequiredMixin, View):
    def post(self, request):
        owner_only(request)
        connection = (StoreConnection.objects.for_account(request.account)
                      .filter(provider="salla").first())
        if connection is not None:
            oauth.disconnect(connection)
            messages.success(request, _("Salla disconnected. Your products are kept."))
        return redirect("settings")


# --- Salla webhook (machine endpoint; routed in config/urls.py outside the language prefix)

@csrf_exempt
@require_POST
def salla_webhook(request):
    """Salla calls this, not a logged-in seller: no login, no CSRF, the HMAC is the auth.
    Nothing from the body is logged or stored; only event, merchant and resource ids."""
    body = request.body
    try:
        signed = verify_signature(body, request.headers.get("X-Salla-Signature"),
                                  settings.SALLA_WEBHOOK_SECRET)
    except (TypeError, ValueError):
        signed = False  # a malformed header is a bad signature, never a 500
    if not signed:
        return HttpResponse(status=401)
    try:
        payload = json.loads(body)
        event = str(payload["event"])
        merchant_id = str(payload.get("merchant", ""))
        data = payload.get("data") or {}
        if not isinstance(data, dict):
            data = {}
    except (ValueError, KeyError, TypeError, AttributeError):
        return HttpResponse(status=400)
    delivery = WebhookDelivery.objects.create(
        provider="salla", event=event[:100], merchant_id=merchant_id[:64],
        resource_id=str(data.get("id", ""))[:64], status="failed")
    try:
        outcome = handle(event, merchant_id, data)
    except Exception as error:  # noqa: BLE001 - any failure must become a 500 so Salla retries
        delivery.error = f"{type(error).__name__}"
        delivery.save(update_fields=["error"])
        logger.error("Salla webhook %s failed: %s", event, type(error).__name__)
        return HttpResponse(status=500)
    delivery.status = outcome
    delivery.save(update_fields=["status"])
    return HttpResponse(outcome, content_type="text/plain")
