"""Public pages: landing and the DEBUG-only styleguide (calculator: views/calculators.py)."""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db.models import Max, Q
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from catalog.models import Channel
from pricing.engine import (
    CostInputs,
    FeeRule,
    FulfilmentBand,
    ListingInputs,
    Target,
    breakdown,
    target_price,
)

# A sample date for the styleguide's "fee table (verified on ...)" tag. The landing
# example itself has NO verified date: its fees are made up (see example_breakdown).
EXAMPLE_VERIFIED_ON = date(2026, 11, 1)


def _example_inputs():
    """The made-up inputs behind the illustrative example (see example_breakdown)."""
    listing = ListingInputs(
        price=Decimal("115.00"),
        weight_g=350,
        longest_cm=Decimal("12"),
        fulfilment_fee_override=None,
        own_shipping=Decimal("0"),
        ad_cost_per_unit=Decimal("8.00"),
        return_rate_pct=Decimal("10"),
        cost_per_return=Decimal("30.00"),
    )
    costs = CostInputs(
        purchase=Decimal("45.00"),
        inbound_shipping=Decimal("0"),
        customs=Decimal("0"),
        packaging=Decimal("0"),
        other=Decimal("0"),
        vat_inclusive=False,
    )
    fees = FeeRule(
        referral_pct=Decimal("0.1304"),  # 115.00 x 13.04% = 14.996 -> 15.00
        min_referral_fee=Decimal("0"),
        fixed_fee=Decimal("0"),
        payment_pct=Decimal("0"),
        bands=(FulfilmentBand(max_weight_g=500, max_longest_cm=Decimal("30"),
                              fee=Decimal("12.00")),),
        verified_on=None,  # invented fees: nothing was verified
        complete=True,
    )
    return listing, costs, fees


def example_breakdown():
    """An ILLUSTRATIVE breakdown of one sale, for the landing page and the styleguide.

    The inputs are made up (not a real seller, not a real channel's fee rates), and the
    page says so. The numbers themselves come from the real profit engine, so the
    example can never disagree with how Hamish actually calculates profit and margin.
    Because the fees are invented, they are tagged "illustrative fee" (never "fee
    table") and there is no verified date, so the note under it says just "Estimate".

    Inputs chosen so the result reads cleanly:
      price 115.00 incl. VAT -> VAT 15.00, net revenue 100.00
      referral 15.00, fulfilment 12.00 (from a weight band), product cost 45.00,
      ads 8.00, returns 10% x 30.00 = 3.00  ->  profit 17.00, margin 17.00% of net revenue.
    """
    listing, costs, fees = _example_inputs()
    result = breakdown(listing, costs, fees, vat_registered=True)

    # One row per deduction. "source" is where the number comes from; None = no source
    # tag (VAT is set by law, not looked up). The two fees are made up for the example,
    # so their source is "illustrative", not the engine's "table".
    # Swatch colours are CSS variables defined in input.css (--color-split-*).
    deductions = [
        ("vat", _("VAT 15%"), result.output_vat, None),
        ("referral", _("Marketplace referral fee"), result.referral_fee, "illustrative"),
        ("fulfilment", _("Fulfilment fee"), result.fulfilment_fee, "illustrative"),
        ("cost", _("Product cost"), result.landed_cost, "seller"),
        ("ads", _("Ads per unit sold"), result.ad_cost, "seller"),
        ("returns", _("Returns allowance"), result.returns_cost, "seller"),
    ]
    price = result.price
    rows = [
        {"key": key, "label": label, "amount": -amount, "source": source,
         "swatch": f"var(--color-split-{key})", "share": float(amount / price * 100)}
        for key, label, amount, source in deductions
    ]
    return {
        "price": price,
        "rows": rows,
        "profit": result.profit,
        "status": "ok",  # the profit badge on the total row
        "verified_on": None,  # the estimate note then reads just "Estimate"
        # Margin as the engine defines it: profit / net revenue (17.00 / 100.00).
        "margin_pct": result.margin_pct,
        # Profit as a share of the VAT-inclusive price: only for the split bar's width.
        # (Not shown as a number, so it can't be mistaken for the margin.)
        "profit_share": float(result.profit / price * 100),
    }


def example_target(margin_pct=Decimal("25")):
    """The price the illustrative example needs for a given margin, from the real engine's
    target-price solver (the same one behind the profit card's "Target price" box).
    Landing page "Target price" tile. Returns {"margin_pct": ..., "price": ...}."""
    listing, costs, fees = _example_inputs()
    price = target_price(listing, costs, fees, vat_registered=True,
                         target=Target(kind="margin_pct", value=margin_pct))
    return {"margin_pct": margin_pct, "price": price}


def fee_sources():
    """The channels whose fees come from a published table, each with the newest date we
    checked that table. The landing page shows this as proof that every fee has a source.

    Real data, not marketing copy: one query over the loaded fee tables. Only tables with
    a source URL count, so physical shops and "other" (no published fees) are left out.
    Returns a list of {"name": ..., "verified_on": date}, newest first.
    """
    published = ~Q(fee_schedules__source_url="")
    channels = (
        Channel.objects.annotate(last_verified=Max("fee_schedules__verified_on", filter=published))
        .filter(last_verified__isnull=False)
        .order_by("-last_verified", "name_en")
    )
    return [{"name": c.display_name, "verified_on": c.last_verified} for c in channels]


class LandingView(TemplateView):
    template_name = "landing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The landing keeps its own floating nav and footer for signed-in sellers too
        # (base.html shows the app sidebar frame only when public_page is not set).
        context["public_page"] = True
        context["example"] = example_breakdown()
        context["fee_sources"] = fee_sources()
        context["target"] = example_target()
        # Everything between the price and the profit, for the closing banner's summary.
        example = context["example"]
        context["example_costs"] = example["profit"] - example["price"]
        return context


class StyleguideView(TemplateView):
    """Every design component on one page, for developers and reviewers.

    The route is always registered, but the view answers 404 unless DEBUG is on,
    so it never shows in production.
    """

    template_name = "styleguide.html"

    def dispatch(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["example"] = example_breakdown()
        context["loss_example"] = Decimal("-6.40")
        context["verified_on"] = EXAMPLE_VERIFIED_ON
        return context
