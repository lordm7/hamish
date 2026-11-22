"""Salla connection views (thin: the logic lives in integrations/salla/oauth.py).

    GET  integrations/salla/connect/     remember a random state, send the seller to Salla
    GET  integrations/salla/callback/    Salla sends the seller back with ?code=&state=
    POST integrations/salla/disconnect/  forget the tokens (products stay)

Owner-only: only the account owner may connect or disconnect a shop.
"""

import secrets

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views import View

from accounts.mixins import AccountRequiredMixin
from integrations.models import StoreConnection
from integrations.salla import oauth
from integrations.salla.sync import run_first_sync
from web.views.settings import owner_only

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
