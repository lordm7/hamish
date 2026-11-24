"""The seller dashboard: the first page after signing in.

Four summary tiles for the whole shop, then one table row per listing (product x
channel) with price, profit, margin and the same status badge as the profit cards,
sorted worst margin first.

Filters and sorting are plain GET parameters, so every state has its own URL:

    ?channel=<code>   only listings on this channel (codes the seller really uses)
    ?status=<status>  loss | thin | nocost | unknown | ok
    ?market=<kind>    best | cheaper | squeezed | losing | nodata (market check verdict)
    ?sort=<key>       margin (default, worst first) | profit | name

The filter form and the column headers send these with htmx (hx-get) and swap only
the table (partials/dashboard_table.html); hx-push-url puts the URL in the address
bar. Without JavaScript the same links and the form load the full page, which renders
the same state from the same query string. Values we do not know are ignored, never
an error.

The summary tiles and the two charts (web/charts.py) always describe the whole shop;
the filters only change the table.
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
from market.services import verdicts_for_rows
from web.breakdown import tone_class
from web.charts import margin_by_channel, status_gauge
from web.views.htmx import vary_on_htmx

# The words of the status filter: the same words as partials/badge.html.
STATUS_LABELS = {
    "loss": _("Loss"),
    "thin": _("Thin margin"),
    "nocost": _("Cost missing"),
    "unknown": _("Fees unknown"),
    "ok": _("Profitable"),
}

# The words of the market filter: the same words as partials/market_badge.html.
MARKET_LABELS = {
    "best": _("Best price"),
    "cheaper": _("Cheaper competitor"),
    "squeezed": _("Squeezed"),
    "losing": _("Losing"),
    "nodata": _("No market data"),
}


class DashboardView(AccountRequiredMixin, View):
    def get(self, request):
        account = request.account
        # The "Sold (30 days)" column only exists for sellers with a store connection.
        show_sales = StoreConnection.objects.for_account(account).filter(
            status="active").exists()
        all_rows = all_dashboard_rows(account, timezone.localdate(), with_sales=show_sales)
        # Only Salla listings have synced sales: hide the column while every row would be "—".
        show_sales = show_sales and any(row.sales is not None for row in all_rows)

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
        market = request.GET.get("market", "")
        if market not in MARKET_LABELS:
            market = ""
        sort = request.GET.get("sort", "")
        if sort not in SORT_KEYS:
            sort = "margin"

        rows = filter_and_sort(all_rows, channel, status, sort)
        # Market verdicts: one offer query for the whole table (market depends on catalog,
        # so this is done here and not in catalog.services).
        verdicts = verdicts_for_rows(account, [row.listing for row in rows])
        for row in rows:
            row.market = verdicts[row.listing.pk]
        if market:
            rows = [row for row in rows if row.market.kind == market]
        for row in rows:
            # Same colour rule as the cards: "at most" figures muted, others by status.
            row.tone_class = tone_class(row.status, row.upper_bound)

        base_url = reverse("dashboard")

        def url_with(**changes):
            """The dashboard URL for the current filters with some values changed."""
            params = {"channel": channel, "status": status, "market": market, "sort": sort,
                      **changes}
            if params["sort"] == "margin":
                params["sort"] = ""  # the default: keep the URL short
            query = urlencode({key: value for key, value in params.items() if value})
            return f"{base_url}?{query}" if query else base_url

        context = {
            "rows": rows,
            "total_rows": len(all_rows),
            "channel": channel,
            "status": status,
            "market": market,
            "sort": sort,
            "filtered": bool(channel or status or market),
            "show_sales": show_sales,
            "sort_urls": {key: url_with(sort=key) for key in SORT_KEYS},
            "clear_url": url_with(channel="", status="", market=""),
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
            # Charts: every listing, whatever the filters (like the summary tiles).
            "bar_chart": margin_by_channel(all_rows, account.thin_margin_pct),
            "gauge": status_gauge(all_rows),
            "today": timezone.localdate(),
            "thin_margin_pct": account.thin_margin_pct,
            "channel_choices": channel_choices,
            "status_choices": [(key, STATUS_LABELS[key]) for key in STATUSES],
            "market_choices": list(MARKET_LABELS.items()),
        })
        return vary_on_htmx(render(request, "dashboard.html", context))
