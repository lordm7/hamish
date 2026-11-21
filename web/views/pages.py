"""Public pages: landing, the calculator placeholder, and the DEBUG-only styleguide."""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

VAT_RATE = Decimal("0.15")


def example_breakdown():
    """An ILLUSTRATIVE breakdown of one sale, for the landing page and the styleguide.

    The numbers are made up to show how the breakdown reads; they are not a real
    seller's data and not real fee rates. The page labels them as an example.
    Each row: key, label, amount (negative = deducted), swatch colour for the split bar.
    """
    price = Decimal("115.00")  # what the customer pays, VAT included
    vat = (price * VAT_RATE / (1 + VAT_RATE)).quantize(Decimal("0.01"))  # 15.00
    deductions = [
        ("vat", _("VAT 15%"), -vat, "#b7c2bf"),
        ("referral", _("Marketplace referral fee"), Decimal("-15.00"), "#0d5560"),
        ("fulfilment", _("Fulfilment fee"), Decimal("-12.00"), "#5e9199"),
        ("cost", _("Product cost"), Decimal("-45.00"), "#56676d"),
        ("ads", _("Ads per unit sold"), Decimal("-8.00"), "#94a6aa"),
        ("returns", _("Returns allowance"), Decimal("-3.00"), "#cdd5d3"),
    ]
    profit = price + sum(amount for _key, _label, amount, _swatch in deductions)
    rows = [
        {"key": key, "label": label, "amount": amount, "swatch": swatch,
         "share": float(-amount / price * 100)}
        for key, label, amount, swatch in deductions
    ]
    return {
        "price": price,
        "rows": rows,
        "profit": profit,
        "profit_share": float(profit / price * 100),
        "margin_pct": (profit / price * 100).quantize(Decimal("0.1")),
    }


class LandingView(TemplateView):
    template_name = "landing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["example"] = example_breakdown()
        return context


class CalculatorStubView(TemplateView):
    """Placeholder so the "calculator" URL name exists. Task 11 replaces it."""

    template_name = "calculator_stub.html"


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
        context["verified_on"] = date(2026, 11, 1)  # sample date for the estimate note
        return context
