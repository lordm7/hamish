"""Calculators on the product page: "what price do I need to reach my target?".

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

from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import AccountRequiredMixin, get_owned_or_404
from catalog.models import Listing
from catalog.services import listing_breakdown, listing_target_price
from pricing.engine import Target
from web.views.products import costs_context, is_htmx, listings_context, target_form


def target_result(listing, form):
    """What partials/target_result.html shows for a valid form (see that template)."""
    kind = form.cleaned_data["kind"]
    value = form.cleaned_data["value"]
    price = listing_target_price(listing, Target(kind, value))
    return {
        "kind": kind,
        "value": value,
        "price": price,  # None = no price up to 100,000 SAR reaches the target
        # Compared with the listing's current price: positive = raise the price.
        "difference": price - listing.price if price is not None else None,
        # Unknown fees or a missing cost make the suggested price too low; the result
        # says so.
        "fees_incomplete": "fees_incomplete" in listing_breakdown(listing).warnings,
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
        context = {**costs_context(request, product), **listings_context(request, product)}
        for item in context["listings"]:
            if item.pk == listing.pk:
                item.target_form, item.target = form, target
        return render(request, "products/detail.html", context)


target_for_listing = TargetForListingView.as_view()
