"""Calculators: the public profit calculator, and the target price on listing cards.

1. The public beginner calculator (no login, saves nothing): see the table further
   down, above PublicCalculatorView.
2. "What price do I need to reach my target?" on each listing card:

    POST listings/<pk>/target/   fields: kind (margin_pct | profit_sar), value

    request                 valid input                        invalid input
    ----------------------  ---------------------------------  ---------------------------
    HTMX (HX-Request)       200 + partials/target_calc.html     200 + the same partial,
                            with the price (or "not reachable") with the field errors
    normal POST (no JS)     200 + the full product page, with  200 + the full product page,
                            the result inside this listing's    with the errors in the card
                            card

Nothing is saved, so a normal POST answers with the page itself (no redirect needed).
GET answers 405: there is nothing to show without a target.

Tenant safety: the listing is loaded with get_owned_or_404(..., account=request.account),
so another seller's listing id answers 404, like a missing one.
"""

from decimal import Decimal

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views import View
from django_ratelimit.decorators import ratelimit

from accounts.mixins import AccountRequiredMixin, get_owned_or_404
from accounts.models import Account
from catalog.models import Listing
from catalog.services import (
    cost_inputs_in_sar,
    listing_breakdown,
    listing_target_price,
    resolve_fees,
)
from pricing.engine import ListingInputs, Target, breakdown, target_price
from web.breakdown import breakdown_context
from web.forms import PublicCalculatorForm
from web.views.htmx import is_htmx, vary_on_htmx
from web.views.market import market_context
from web.views.products import costs_context, listings_context, target_form

ZERO = Decimal("0")


def target_result(listing, form):
    """What partials/target_result.html shows for a valid form (see that template)."""
    kind = form.cleaned_data["kind"]
    value = form.cleaned_data["value"]
    price = listing_target_price(listing, Target(kind, value))
    current = listing_breakdown(listing)
    return {
        "kind": kind,
        "value": value,
        "price": price,  # None = no price up to 100,000 SAR reaches the target
        # Compared with the listing's current price: positive = raise the price.
        "difference": price - listing.price if price is not None else None,
        # Unknown fees or a missing cost make the suggested price too low; the result
        # says so.
        "fees_incomplete": "fees_incomplete" in current.warnings,
        # The seller ships it but entered no shipping cost: the price needed is higher.
        "shipping_unknown": "shipping_unknown" in current.warnings,
        "no_cost": listing.product.cost_on(timezone.localdate()) is None,
    }


class TargetForListingView(AccountRequiredMixin, View):
    """The target-price calculator of one listing card (see the module docstring)."""

    http_method_names = ["post"]

    def post(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        form = target_form(request, listing, data=request.POST)
        if form.is_valid():
            target = target_result(listing, form)
        else:
            target = None
            # Focus the first invalid field after the swap (htmx focuses [autofocus]).
            first_error = next(iter(form.errors))
            if first_error in form.fields:
                form.fields[first_error].widget.attrs["autofocus"] = True

        if is_htmx(request):
            context = {"listing": listing, "form": form, "target": target}
            return render(request, "partials/target_calc.html", context)

        # No JavaScript: the whole product page, with the result in this listing's card.
        product = listing.product
        context = {**costs_context(request, product), **listings_context(request, product),
                   **market_context(request, product)}
        for item in context["listings"]:
            if item.pk == listing.pk:
                item.target_form, item.target = form, target
        return render(request, "products/detail.html", context)


target_for_listing = TargetForListingView.as_view()


# --- The public beginner calculator -----------------------------------------------------
#
#     GET/POST /calculator/   public: anonymous AND logged-in users get the same page
#
#     request                 valid input                     invalid or incomplete input
#     ----------------------  ------------------------------  ------------------------------
#     GET                     the page, empty form, neutral result ("fill in price and cost")
#     HTMX POST (live, while  200 + partials/calc_result.html  200 + the same partial in its
#     typing; hx-target is    with the breakdown (+ the new     neutral state: no numbers,
#     #calc-result only)      category list out of band when    no field errors (they would
#                             the channel changed)              appear while still typing)
#     normal POST (submit     200 + the full page with the     200 + the full page with the
#     button, or no JS)       result                            field errors in the form
#
# Nothing is saved and no account data is read: resolve_fees(account=None, ...) uses only
# the global fee tables, so a logged-in seller's overrides or VAT status never leak in.
# POST responses branch on HX-Request, so they carry "Vary: HX-Request" (vary_on_htmx).

# The "thin margin" line for a visitor without an account: the same default as a new
# Account, so the badge matches what a new seller would see after signing up.
PUBLIC_THIN_MARGIN_PCT = Account._meta.get_field("thin_margin_pct").default

# The calculator has no Settings page or listing to "enter it in", so an unknown fee
# says why it is missing instead.
PUBLIC_UNKNOWN_HINTS = {
    "fulfilment": _("Unknown: enter your fulfilment fee to count it"),
    "referral": _("Unknown: not in our fee table yet"),
    "fixed": _("Unknown: not in our fee table yet"),
    "payment": _("Unknown: not in our fee table yet"),
}


def calculate(data):
    """The result of a valid PublicCalculatorForm: the breakdown card and the target.

    Same path as a saved listing: the fee table via resolve_fees() (with no account),
    then the pure engine. Costs are converted to SAR with the typed exchange rate.
    """
    channel = data["channel"]
    method = data["fulfilment_method"]  # "fba", "fbn" or "" (ships it themselves)
    fees, _schedule = resolve_fees(None, channel, data["category"], method,
                                   timezone.localdate())
    costs = cost_inputs_in_sar(
        data["purchase"], data["inbound_shipping"], data["customs"], data["packaging"],
        other=ZERO,  # the calculator has no "other costs" box
        fx_rate=data["fx_rate"],  # 1 for SAR
        # Ticked: the amounts include 15% VAT, which a registered seller reclaims (the
        # engine divides by 1.15). Not registered: costs count as typed either way.
        vat_inclusive=data["costs_include_vat"],
    )
    inputs = ListingInputs(
        price=data["price"],
        weight_g=None,  # no FBA/FBN size bands are loaded yet (see the fee field's help)
        longest_cm=None,
        fulfilment_fee_override=data["fulfilment_fee"],  # None = unknown, or self-ship
        own_shipping=data["own_shipping"],
        ad_cost_per_unit=data["ad_cost_per_unit"],
        return_rate_pct=data["return_rate_pct"],
        cost_per_return=data["cost_per_return"],
    )
    vat_registered = data["vat_registered"]
    result = breakdown(inputs, costs, fees, vat_registered)
    card = breakdown_context(
        result,
        vat_registered=vat_registered,
        fulfilment_method=method,
        has_cost=True,  # the purchase price is a required field
        thin_margin_pct=PUBLIC_THIN_MARGIN_PCT,
        return_rate_pct=data["return_rate_pct"],
        cost_per_return=data["cost_per_return"],
        unknown_hints=PUBLIC_UNKNOWN_HINTS,
        hide_empty_extras=True,  # ads/returns rows only when the visitor entered some
    )

    target = None
    if data["target_margin"] is not None:
        price = target_price(inputs, costs, fees, vat_registered,
                             Target("margin_pct", data["target_margin"]))
        target = {
            "kind": "margin_pct",
            "value": data["target_margin"],
            "price": price,  # None = not reachable up to 100,000 SAR
            "difference": price - data["price"] if price is not None else None,
            # Unknown fees make the needed price higher: the result says "at least".
            "fees_incomplete": card["upper_bound"],
            "no_cost": False,
        }
    return {"card": card, "target": target}


def calculator_rate(group, request):
    """The rate limit, read on every request so CALCULATOR_RATE can change in tests."""
    return settings.CALCULATOR_RATE


class PublicCalculatorView(View):
    """The public profit calculator (see the table above)."""

    def get(self, request):
        # A signed-in seller's VAT answer is already in their settings: start from it.
        account = getattr(request, "account", None)
        seller_vat = account.vat_registered if account else None
        form = PublicCalculatorForm(seller_vat_registered=seller_vat)
        return self.page(request, form, result=None)

    # Anyone can call this without logging in, so each IP gets CALCULATOR_RATE posts per
    # minute (default "30/m"). block=False: we do not raise; post() checks request.limited
    # and answers a friendly 429 page. GET is never limited (method="POST").
    @method_decorator(ratelimit(key="ip", rate=calculator_rate, method="POST", block=False))
    def post(self, request):
        if request.limited:
            return self.too_many_requests(request)
        form = PublicCalculatorForm(request.POST)
        result = calculate(form.cleaned_data) if form.is_valid() else None
        if is_htmx(request):
            context = {"form": form, "result": result, "live": True}
            return vary_on_htmx(render(request, "partials/calc_result.html", context))
        if form.errors:
            # Full page with errors: put the keyboard focus on the first invalid field.
            first_error = next(iter(form.errors))
            if first_error in form.fields:
                form.fields[first_error].widget.attrs["autofocus"] = True
        return vary_on_htmx(self.page(request, form, result))

    def too_many_requests(self, request):
        """429 with a short message: a small partial for the live (HTMX) posts, which swap
        it into the result area, and the full page with the message otherwise."""
        if is_htmx(request):
            response = render(request, "partials/calc_rate_limited.html", status=429)
        else:
            response = render(request, "rate_limited.html", status=429)
        response["Retry-After"] = "60"
        return vary_on_htmx(response)

    def page(self, request, form, result):
        return render(request, "calculator.html", {"form": form, "result": result})


public_calculator = PublicCalculatorView.as_view()
