"""Account settings and the seller's own fee rates (fee overrides).

    GET/POST settings/                       name, VAT registration, margin lines
    POST     settings/sync/                  refresh the Salla store now (owner, 1 per 5 min)
    GET/POST settings/overrides/new/         add a fee override (inline HTMX form)
    GET/POST settings/overrides/<pk>/delete/ confirmation page (GET), delete (POST)

The settings form is a plain form: a successful POST redirects back to the page
(post/redirect/get). The override form sits inline on the same page and follows the
product page's HTMX pattern (see the docstring of web/views/products.py): errors answer
200 with the form partial, which replaces itself; success answers with the whole
#fee-overrides section (HX-Retarget) plus the message out of band. Without JavaScript the
same URLs work as plain pages.

The category list depends on the channel. When the seller picks a channel, htmx GETs
settings/overrides/new/?channel=<id> and keeps only the category field from the answer
(hx-select="#override-category"), so the fee boxes the seller already filled stay put.

Tenant safety: the settings form always edits request.account; a new override gets its
account from the server; delete loads the override with get_owned_or_404, so another
seller's id answers 404. Only owners (Membership.role == "owner") may change anything;
others see the settings page read-only (no add or delete buttons) and get 403 on every
POST and on the delete confirmation page.
"""

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from accounts.mixins import AccountRequiredMixin, get_owned_or_404, is_account_owner
from catalog.models import AccountFeeOverride, Product
from integrations.models import StoreConnection
from integrations.salla.sync import sync_store
from web.forms import DUPLICATE_OVERRIDE, AccountSettingsForm, FeeOverrideForm, plain_decimal
from web.links import OVERRIDES_SECTION, fee_overrides_url
from web.views.common import category_labels, save_or_duplicate_error
from web.views.htmx import is_htmx, section_response, vary_on_htmx


def owner_only(request):
    """Refuse a change (403) unless the user owns the account."""
    if not is_account_owner(request.user, request.account):
        raise PermissionDenied


def override_form(request, data=None, initial=None):
    """A new-override form; the instance carries the account, never the POST data.

    Picking a channel GETs this form again with ?channel=<id> and swaps in only its
    category field (hx-select), see the module docstring.
    """
    instance = AccountFeeOverride(account=request.account)
    form = FeeOverrideForm(data=data, initial=initial, instance=instance,
                           account=request.account, auto_id="override-%s")
    form.fields["channel"].widget.attrs.update({
        "hx-get": reverse("override_create"),
        "hx-trigger": "change",
        "hx-target": "#override-category",
        "hx-select": "#override-category",
        "hx-swap": "outerHTML",
    })
    return form


def as_percent(fraction):
    """A stored fraction as the percent the seller typed (0.0225 -> 2.25), or None."""
    return plain_decimal(fraction * 100) if fraction is not None else None


def overrides_context(request, form=None):
    """Everything partials/override_section.html needs."""
    overrides = list(
        AccountFeeOverride.objects.for_account(request.account)
        .select_related("channel").order_by("channel_id", "category_code")
    )
    labels = category_labels({override.channel_id for override in overrides})
    for override in overrides:
        code = override.category_code
        # Blank = the whole channel; a code not in the fee tables shows as typed.
        override.category_label = labels.get((override.channel_id, code), code) if code else ""
        override.referral_percent = as_percent(override.referral_pct)
        override.payment_percent = as_percent(override.payment_pct)
    return {
        "overrides": overrides,
        "override_form": form or override_form(request),
        "can_edit": is_account_owner(request.user, request.account),
        "inline": True,
    }


def stores_context(request):
    """The "Your stores" card: this account's Salla connection (or None)."""
    connection = (StoreConnection.objects.for_account(request.account)
                  .filter(provider="salla").first())
    return {
        "store_connection": connection,
        "salla_configured": bool(settings.SALLA_CLIENT_ID),
    }


def setup_items(request, store_connection, salla_configured, overrides):
    """The checklist at the top of settings: each item says what is done and what is optional.

    Each item is a dict: label, status ("done", "todo" or "optional"), text, and href (the
    section it leads to, or a page for the products).
    """
    account = request.account
    products = Product.objects.for_account(account).count()
    if store_connection and store_connection.status == "active":
        store = ("done", _("Connected: %(store)s")
                 % {"store": store_connection.store_name or store_connection.merchant_id})
    elif store_connection and store_connection.status == "needs_reauth":
        store = ("todo", _("Expired: reconnect to sync new sales"))
    elif salla_configured:
        store = ("optional", _("Not connected. Optional."))
    else:
        store = ("optional", _("Not available yet."))
    return [
        {"label": _("Business details"), "status": "done",
         "text": _("Saved"), "href": "#business"},
        {"label": _("Your store"), "status": store[0], "text": store[1], "href": "#stores"},
        {"label": _("Products"),
         "status": "done" if products else "todo",
         "text": _("Products added: %(count)s") % {"count": products} if products
         else _("Add your first product"),
         "href": reverse("product_list") if products else reverse("product_create")},
        {"label": _("Your own fees"),
         "status": "done" if overrides else "optional",
         "text": _("Own rates entered: %(count)s") % {"count": len(overrides)} if overrides
         else _("None entered. Optional: the fee tables are used."),
         "href": "#fee-overrides"},
    ]


class SettingsView(AccountRequiredMixin, View):
    template_name = "settings.html"

    def get(self, request):
        form = AccountSettingsForm(instance=request.account)
        return self.page(request, form)

    def post(self, request):
        owner_only(request)
        form = AccountSettingsForm(request.POST, instance=request.account)
        if not form.is_valid():
            return self.page(request, form)
        form.save()
        messages.success(request, _("Settings saved."))
        return redirect("settings")

    def page(self, request, form):
        if not is_account_owner(request.user, request.account):
            for field in form.fields.values():
                field.disabled = True  # read-only for members who are not owners
        context = {"form": form, **overrides_context(request), **stores_context(request)}
        context["setup"] = setup_items(request, context["store_connection"],
                                       context["salla_configured"], context["overrides"])
        return render(request, self.template_name, context)


# "Sync now" may run once per account every 5 minutes (it calls Salla inline).
SYNC_NOW_SECONDS = 300


class SyncNowView(AccountRequiredMixin, View):
    """Owner-only POST: refresh this account's Salla products and orders right now.

    Throttled with the cache (cache.add only succeeds when the key is absent, so two
    clicks cannot both pass). The cache is per server process, which is enough as a
    guard against button mashing; the nightly sync_stores job is the real schedule.
    """

    http_method_names = ["post"]

    def post(self, request):
        owner_only(request)
        connection = (StoreConnection.objects.for_account(request.account)
                      .filter(provider="salla", status="active").first())
        if connection is None:
            messages.error(request, _("Connect your Salla store first."))
        elif not cache.add(f"sync-now-{request.account.pk}", True, SYNC_NOW_SECONDS):
            messages.warning(request, _("Already synced a moment ago. Try again in a few "
                                        "minutes."))
        else:
            try:
                sync_store(connection)
                messages.success(request, _("Sync finished."))
            except Exception as error:  # noqa: BLE001 - recorded and shown, never raised
                connection.refresh_from_db()
                connection.last_error = f"Sync failed: {error}"[:500]
                connection.save(update_fields=["last_error"])
                messages.error(request, _("The sync failed. See the details under Your stores."))
        return redirect("settings")


class OverrideCreateView(AccountRequiredMixin, View):
    """Add a fee override. Inline on the settings page (HTMX) or as its own page."""

    def get(self, request):
        # ?channel=<id> narrows the category list (see the module docstring).
        initial = {"channel": request.GET.get("channel", "")}
        return self.form_response(request, override_form(request, initial=initial))

    def post(self, request):
        owner_only(request)
        form = override_form(request, data=request.POST)
        override = None
        if form.is_valid():
            override = save_or_duplicate_error(form, "category_code", DUPLICATE_OVERRIDE)
        if override is None:
            return self.form_response(request, form)
        messages.success(request, _("Your rates for %(channel)s are saved. Every profit "
                                    "figure on that channel now uses them.")
                         % {"channel": override.channel.display_name})
        if is_htmx(request):
            return section_response(request, "partials/override_section.html",
                                    overrides_context(request), OVERRIDES_SECTION)
        return redirect(fee_overrides_url())

    def form_response(self, request, form):
        context = {"override_form": form, "inline": is_htmx(request)}
        if is_htmx(request):
            return vary_on_htmx(render(request, "partials/override_form.html", context))
        context.update(title=_("Add your own fee rates"))
        return vary_on_htmx(render(request, "settings_subform.html", context))


class OverrideDeleteView(AccountRequiredMixin, View):
    """GET shows a confirmation page; POST deletes. HTMX asks with hx-confirm first."""

    def get(self, request, pk):
        override = get_owned_or_404(AccountFeeOverride, account=request.account, pk=pk)
        owner_only(request)  # after the lookup: another account's id is still a 404
        context = {
            "title": _("Delete these rates?"),
            "object_name": override_name(override),
            "consequence": _("Profit on this channel goes back to the fee table's rates "
                             "(or “Fees unknown” where the table has none)."),
            "confirm_label": _("Delete rates"),
            "cancel_url": fee_overrides_url(),
        }
        return render(request, "products/confirm_delete.html", context)

    def post(self, request, pk):
        override = get_owned_or_404(AccountFeeOverride, account=request.account, pk=pk)
        owner_only(request)
        name = override_name(override)
        override.delete()
        messages.success(request, _("Deleted your rates for %(name)s.") % {"name": name})
        if is_htmx(request):
            return section_response(request, "partials/override_section.html",
                                    overrides_context(request), OVERRIDES_SECTION)
        return redirect(fee_overrides_url())


def override_name(override):
    """e.g. "Salla · All categories" in the page's language."""
    code = override.category_code
    if code:
        category = category_labels({override.channel_id}).get((override.channel_id, code), code)
    else:
        category = _("All categories")
    return f"{override.channel.display_name} · {category}"
