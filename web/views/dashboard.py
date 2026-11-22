"""The seller dashboard: the first page after signing in.

Four summary tiles for the whole shop, then one table row per listing (product x
channel) with price, profit, margin and the same status badge as the profit cards,
sorted worst margin first.

Filters and sorting are plain GET parameters, so every state has its own URL:

    ?channel=<code>   only listings on this channel (codes the seller really uses)
    ?status=<status>  loss | thin | nocost | unknown | ok
    ?sort=<key>       margin (default, worst first) | profit | name

The filter form and the column headers send these with htmx (hx-get) and swap only
the table (partials/dashboard_table.html); hx-push-url puts the URL in the address
bar. Without JavaScript the same links and the form load the full page, which renders
the same state from the same query string. Values we do not know are ignored, never
an error.

The summary tiles always describe the whole shop; the filters only change the table.
"""

from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext_lazy as _
from django.views import View

from accounts.mixins import AccountRequiredMixin
from catalog.models import Product
from catalog.services import (
    SORT_KEYS,
    STATUSES,
    all_dashboard_rows,
    dashboard_summary,
    filter_and_sort,
)
from integrations.models import StoreConnection
from web.breakdown import tone_class
from web.views.htmx import vary_on_htmx

# The words of the status filter: the same words as partials/badge.html.
STATUS_LABELS = {
    "loss": _("Loss"),
    "thin": _("Thin margin"),
    "nocost": _("Cost missing"),
    "unknown": _("Fees unknown"),
    "ok": _("Profitable"),
}


class DashboardView(AccountRequiredMixin, View):
    def get(self, request):
        account = request.account
        # The "Sold (30 days)" column only exists for sellers with a store connection.
        show_sales = StoreConnection.objects.for_account(account).filter(
            status="active").exists()
        all_rows = all_dashboard_rows(account, timezone.localdate(), with_sales=show_sales)

        # Channel choices: only the channels this seller has listings on, by name.
        channels = {row.listing.channel.code: row.listing.channel for row in all_rows}
        channel_choices = sorted(
            ((code, ch.display_name) for code, ch in channels.items()),
            key=lambda choice: choice[1].casefold(),
        )

        # Read the filters; anything we do not know is treated as "not set".
        channel = request.GET.get("channel", "")
        if channel not in channels:
            channel = ""
        status = request.GET.get("status", "")
        if status not in STATUSES:
            status = ""
        sort = request.GET.get("sort", "")
        if sort not in SORT_KEYS:
            sort = "margin"

        rows = filter_and_sort(all_rows, channel, status, sort)
        for row in rows:
            # Same colour rule as the cards: "at most" figures muted, others by status.
            row.tone_class = tone_class(row.status, row.upper_bound)

        base_url = reverse("dashboard")

        def url_with(**changes):
            """The dashboard URL for the current filters with some values changed."""
            params = {"channel": channel, "status": status, "sort": sort, **changes}
            if params["sort"] == "margin":
                params["sort"] = ""  # the default: keep the URL short
            query = urlencode({key: value for key, value in params.items() if value})
            return f"{base_url}?{query}" if query else base_url

        context = {
            "rows": rows,
            "total_rows": len(all_rows),
            "channel": channel,
            "status": status,
            "sort": sort,
            "filtered": bool(channel or status),
            "show_sales": show_sales,
            "sort_urls": {key: url_with(sort=key) for key in SORT_KEYS},
            "clear_url": url_with(channel="", status=""),
        }

        # An htmx filter or sort request only needs the table. (A history-restore
        # request, sent when the browser's cache misses, needs the full page.)
        htmx = getattr(request, "htmx", None)
        if htmx and not htmx.history_restore_request:
            return vary_on_htmx(render(request, "partials/dashboard_table.html", context))

        context.update({
            "has_products": bool(all_rows)
            or Product.objects.for_account(account).exists(),
            "summary": dashboard_summary(all_rows),
            "thin_margin_pct": account.thin_margin_pct,
            "channel_choices": channel_choices,
            "status_choices": [(key, STATUS_LABELS[key]) for key in STATUSES],
        })
        return vary_on_htmx(render(request, "dashboard.html", context))
