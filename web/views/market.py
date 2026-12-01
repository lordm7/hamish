"""The "Market check" section of the product page: check now, then Yes / No per offer.

It follows the HTMX pattern documented in web/views/products.py: every action is a
POST that works without JavaScript (it redirects back to the product page) and, with
HTMX, answers with the updated section plus the flash message out of band.

Tenant safety: the product or offer is loaded ONLY with get_owned_or_404(...,
account=request.account, ...), so another seller's id answers 404. Each seller's
offers, confirmations and rejections stay in their own account.

The section id is per product ("market-<pk>"), so one page can show several products'
sections (the Market page does) and an HTMX response always replaces the right one.
"""

from datetime import timedelta

from django.contrib import messages
from django.db.models import prefetch_related_objects
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View

from accounts.mixins import AccountRequiredMixin, get_owned_or_404
from catalog.models import Listing, Product
from market.budget import manual_checks_left
from market.models import FRESH_DAYS, CompetitorOffer
from market.providers import provider_for
from market.services import (
    BudgetExhausted,
    ManualLimitReached,
    MarketUnavailable,
    alert_is_active,
    attention_product_ids,
    dismiss_alert,
    last_done_check,
    listing_verdict,
    run_check,
    set_offer_status,
)
from web.templatetags.money import money
from web.views.htmx import is_htmx, section_response

SECTION_TEMPLATE = "partials/market_section.html"


def market_section_id(product):
    """The HTML id of one product's Market check section (also the HTMX swap target)."""
    return f"market-{product.pk}"


def market_context(request, product):
    """Everything partials/market_section.html needs for one product."""
    account = request.account
    today = timezone.localdate()
    fresh_since = today - timedelta(days=FRESH_DAYS)

    offers = list(CompetitorOffer.objects.for_account(account).filter(product=product))
    pending = [o for o in offers if o.status == "pending"]
    confirmed = sorted((o for o in offers if o.status == "confirmed"),
                       key=lambda o: o.latest_price)
    for offer in confirmed:
        # An offer not seen for 14 days is shown, but no longer counts toward the verdict.
        offer.is_fresh = timezone.localtime(offer.last_seen).date() >= fresh_since

    # One verdict per listing, all judged against the same fresh confirmed prices.
    # (same rule as services.fresh_confirmed_prices, from the offers already loaded)
    prices = [o.latest_price for o in confirmed if o.is_fresh]  # cheapest first
    listings = product.listings.select_related("channel", "account").order_by("channel_id")
    # Load the product's costs once: each verdict asks "is a cost entered?" (cost_on uses
    # the prefetched costs), so the queries do not grow with the number of listings.
    prefetch_related_objects([product], "costs")
    verdicts = []
    for listing in listings:
        listing.product = product  # already loaded; saves a query per listing
        verdict = listing_verdict(listing, prices, today)
        verdicts.append((listing, verdict, alert_is_active(listing, verdict)))

    provider = provider_for(account)  # None: market check not switched on (production)
    last_check = last_done_check(product)
    # The label says where the SHOWN offers came from: the last check's provider, or the
    # current one when nothing has been checked yet.
    source = last_check.provider if last_check else (provider.name if provider else "")
    return {
        "product": product,
        "section_id": market_section_id(product),
        "market_available": provider is not None,
        "pending": pending,
        "confirmed": confirmed,
        "last_check": last_check,
        "checks_left": manual_checks_left(account),
        "verdicts": verdicts,
        "target_margin_pct": account.target_margin_pct,
        # The fake provider invents the offers: say so instead of "Google search".
        "is_demo_data": source == "fake",
    }


def card_rows(verdicts):
    """The listing rows for a Market page card: (listing, verdict, alert_active, gap, size).

    gap is the seller's price minus the cheapest competitor's (positive = they are
    cheaper), None when there is no competitor price yet. size is its absolute value,
    used for the "above by" / "below by" wording.
    """
    rows = []
    for listing, verdict, alert_active in verdicts:
        if verdict.competitor_price is None:
            gap = None
            size = None
        else:
            gap = listing.price - verdict.competitor_price
            size = abs(gap)
        rows.append((listing, verdict, alert_active, gap, size))
    return rows


def market_response(request, product):
    """Success for every action: the section (HTMX) or back to the product page (no JS).

    For HTMX the answer also carries the product's card rows on the Market page, as an
    out-of-band swap (partials/market_card_rows.html), so the card behind the details
    window shows the new price and status straight away. On the product page that
    element does not exist and htmx ignores it.
    """
    if is_htmx(request):
        context = market_context(request, product)
        response = section_response(request, SECTION_TEMPLATE, context,
                                    market_section_id(product))
        rows_html = render_to_string(
            "partials/market_card_rows.html",
            {"product": product, "rows": card_rows(context["verdicts"]), "oob": True},
            request=request,
        )
        response.write(rows_html)
        return response
    return redirect(reverse("product_detail", args=[product.pk]) + "#" + market_section_id(product))


class MarketView(AccountRequiredMixin, View):
    """GET: every product that needs attention (offers to review or a price alert).

    Each product is rendered with the same section as the product page, so check, Yes/No,
    set price and "Not now" all work here too (their answers replace "market-<pk>").
    """

    def get(self, request):
        account = request.account
        products = Product.objects.for_account(account).filter(
            pk__in=attention_product_ids(account)).order_by("name_en", "id")
        # One card per product: a summary (each listing's price against the cheapest
        # competitor) and a dialog with the full Market check section for the details.
        cards = []
        for product in products:
            context = market_context(request, product)
            cards.append({
                "product": product,
                "section": render_to_string(SECTION_TEMPLATE, context, request=request),
                "rows": card_rows(context["verdicts"]),
            })
        return render(request, "market.html", {
            "cards": cards,
            # No provider (production without a search key): the page must not promise
            # searches or weekly checks that never run. The template says so instead.
            "market_available": provider_for(account) is not None,
            "checks_left": manual_checks_left(account),
        })


class MarketCheckView(AccountRequiredMixin, View):
    """POST: search for competitor offers for this product now (a "manual" check)."""

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        try:
            check = run_check(product, "manual")
        except BudgetExhausted:
            messages.warning(request, _("Daily search limit reached. Next check tomorrow."))
        except ManualLimitReached:
            messages.warning(request,
                             _("You've used today's manual checks. Next check tomorrow."))
        except MarketUnavailable:
            messages.info(request, _("Market check isn't switched on yet."))
        else:
            if check.status == "done":
                # "New" = first stored during this check (older pending offers do not count).
                new_matches = CompetitorOffer.objects.for_account(request.account).filter(
                    product=product, status="pending", first_seen__gte=check.started_at).count()
                messages.success(
                    request,
                    _("Market check done: %(count)s new matches to review.")
                    % {"count": new_matches},
                )
            else:
                messages.error(
                    request, _("The search didn't work this time. Please try again later."))
        return market_response(request, product)


class OfferAnswerView(AccountRequiredMixin, View):
    """POST: the seller answers "Is this your product?" (confirm or reject one offer)."""

    new_status = ""  # "confirmed" or "rejected", set by the two subclasses below

    def post(self, request, pk):
        offer = get_owned_or_404(CompetitorOffer, account=request.account, pk=pk)
        # Only a waiting offer can be answered; a repeated click changes nothing.
        if offer.status == "pending":
            set_offer_status(offer, self.new_status)
        return market_response(request, offer.product)


class OfferConfirmView(OfferAnswerView):
    new_status = "confirmed"


class OfferRejectView(OfferAnswerView):
    new_status = "rejected"


class SetPriceView(AccountRequiredMixin, View):
    """POST: set the listing's price to the cheapest competitor price (one click).

    The price is NEVER read from the request. The server recomputes the verdict and
    only acts when it says matching the competitor is safe (profitable, above the target
    margin, nothing unknown); otherwise nothing changes and the seller is told why.
    Hamish only changes its own number: the seller must change it on the channel too.
    """

    def post(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        product = listing.product
        verdict = listing_verdict(listing)
        if not verdict.can_set_price:
            messages.warning(request, _("There's no safe price to suggest right now."))
            return market_response(request, product)

        listing.price = verdict.competitor_price
        listing.save(update_fields=["price"])
        text = _("Price set to %(price)s in Hamish. Change it on %(channel)s too.") % {
            "price": money(listing.price),
            "channel": listing.channel.display_name,
        }
        if product.source == "salla":
            # The nightly sync copies prices from Salla, so it would undo this change.
            text += " " + _("The nightly Salla sync will put the old price back "
                            "until you change it on Salla.")
        messages.success(request, text)

        response = market_response(request, product)
        if is_htmx(request):
            # The profit card on the page changed too: swap the listings section out of band.
            # (imported here: web.views.products imports this module for market_context)
            from web.views.products import listings_context

            context = listings_context(request, product)
            context["oob"] = True
            response.content += render_to_string(
                "partials/listing_section.html", context, request=request).encode()
        return response


class DismissAlertView(AccountRequiredMixin, View):
    """POST: "Not now": hide this listing's alert until the competitor gets cheaper."""

    def post(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        verdict = listing_verdict(listing)
        if alert_is_active(listing, verdict):
            dismiss_alert(listing, verdict)
        return market_response(request, listing.product)
