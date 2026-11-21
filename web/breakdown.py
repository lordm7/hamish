"""Turn the engine's Breakdown into what a profit card shows (rows, status, warnings).

The engine (pricing/engine.py) returns numbers; this module decides how to present them:
which rows to show and in what order, the label and source tag of each row, the status
badge, and readable text for each warning code. It has no database access, so it is
easy to test and the product page can call it once per listing.

Waterfall order (every deduction is shown as a negative amount):
    Sale price (VAT included)
    VAT 15%                          registered: taken out; not registered: a 0 line saying so
    Referral fee                     each fee row carries its source tag
    Fixed fee                        hidden when it is 0 and comes from the fee table
    Payment fee
    Fulfilment fee · <method>
    VAT on fees (not reclaimable)    only when NOT VAT-registered
    Product cost (landed)
    Your shipping                    only when the listing has some
    Ads per unit sold
    Returns allowance
    Profit per sale                  with the status badge

An "unknown" fee is never shown as a silent 0.00: the row says it is not counted and
tells the seller where to enter it.
"""

from decimal import Decimal

from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from pricing.engine import Breakdown
from web.templatetags.money import money, plain_number

ZERO = Decimal("0")

# Short names for the fulfilment method, shown next to the fulfilment fee.
FULFILMENT_SHORT = {
    "": _("Self-ship"),
    "fba": "FBA",
    "fbn": "FBN",
    "fbp": "FBP",
}

# The engine's warning codes (plus "no_cost", added here) as sentences for the seller.
WARNING_MESSAGES = {
    "fees_incomplete": _("Some fees are unknown, so the real profit is probably lower."),
    "fulfilment_fee_missing": _(
        "No size band matches this product, so the fulfilment fee is unknown. Add its "
        "weight and longest side, or enter your fulfilment fee on the listing."
    ),
    "no_cost": _(
        "No product cost entered yet, so this profit leaves out what the product costs you."
    ),
}

UNKNOWN_FEE_HINT = _("Unknown: enter it in Settings or on the listing")
NO_COST_HINT = _("No cost entered yet: add it under Costs")
NOT_CHARGED_HINT = _("Not charged: you ship it yourself")


def profit_status(result: Breakdown, thin_margin_pct: Decimal, has_cost=True) -> str:
    """The badge for a breakdown: loss, thin, nocost, unknown or ok (checked in that order).

    A missing cost or unknown fees can only make the profit lower, so a loss or a thin
    margin is still true; only an "ok" result becomes "nocost" (no product cost entered)
    or "unknown" (some fees missing), because we cannot call it profitable.
    """
    if result.profit < 0:
        return "loss"
    if result.margin_pct is None or result.margin_pct < thin_margin_pct:
        return "thin"
    if not has_cost:
        return "nocost"
    if "fees_incomplete" in result.warnings:
        return "unknown"
    return "ok"


# Text colour of the margin/ROI tiles per status. Literal class names, so Tailwind
# finds them in this file (a class built in the template would need a safelist).
STATUS_TEXT_CLASS = {"ok": "text-ok", "thin": "text-thin", "loss": "text-loss"}


def _row(key, label, amount, source="", source_label="", unknown=False, detail=""):
    """One waterfall row. `amount` is what the seller pays, shown as a deduction."""
    return {
        "key": key,
        "label": label,
        "amount": -amount,
        "source": source,
        "source_label": source_label,
        "unknown": unknown,
        "detail": detail,
        "swatch": f"var(--color-split-{key})",
    }


def _fee_row(key, label, amount, source):
    """A marketplace fee row; an unknown fee says so instead of showing 0.00."""
    if source == "unknown" and amount == ZERO:
        return _row(key, label, amount, source="unknown", source_label=UNKNOWN_FEE_HINT,
                    unknown=True)
    if source == "none":  # the channel does not charge it (self-ship fulfilment)
        return _row(key, label, amount, source="none", source_label=NOT_CHARGED_HINT)
    return _row(key, label, amount, source=source)


def waterfall_rows(result: Breakdown, *, vat_registered, fulfilment_method, has_cost,
                   return_detail=""):
    """The deduction rows between the sale price and the profit (see module docstring)."""
    sources = result.fee_sources
    rows = []

    if vat_registered:
        rows.append(_row("vat", _("VAT 15%"), result.output_vat))
    else:
        rows.append(_row("vat", _("No VAT registration: no output VAT"), ZERO))

    rows.append(_fee_row("referral", _("Referral fee"), result.referral_fee,
                         sources["referral"]))
    if not (result.fixed_fee == ZERO and sources["fixed"] == "table"):
        rows.append(_fee_row("fixed", _("Fixed fee"), result.fixed_fee, sources["fixed"]))
    rows.append(_fee_row("payment", _("Payment fee"), result.payment_fee, sources["payment"]))
    method = FULFILMENT_SHORT.get(fulfilment_method, fulfilment_method)
    rows.append(_fee_row("fulfilment", _("Fulfilment fee · %(method)s") % {"method": method},
                         result.fulfilment_fee, sources["fulfilment"]))
    if not vat_registered:
        rows.append(_row("feevat", _("VAT on fees (not reclaimable)"), result.fee_vat_cost))

    if has_cost:
        rows.append(_row("cost", _("Product cost (landed)"), result.landed_cost,
                         source="seller"))
    else:
        rows.append(_row("cost", _("Product cost (landed)"), result.landed_cost,
                         source="unknown", source_label=NO_COST_HINT, unknown=True))
    if result.own_shipping:
        rows.append(_row("shipping", _("Your shipping"), result.own_shipping, source="seller"))
    rows.append(_row("ads", _("Ads per unit sold"), result.ad_cost, source="seller"))
    rows.append(_row("returns", _("Returns allowance"), result.returns_cost, source="seller",
                     detail=return_detail))
    return rows


def card_context(listing, result: Breakdown, account, has_cost) -> dict:
    """Everything partials/breakdown_card.html needs for one listing."""
    product = listing.product
    return_detail = ""
    if product.return_rate_pct and product.cost_per_return:
        # e.g. "8% of sales × 25.00 SAR per return". The numbers sit in <bdi> so they
        # keep their order inside Arabic text.
        return_detail = format_html(
            _("{rate} of sales × {cost} SAR per return"),
            rate=format_html('<bdi class="money">{}%</bdi>',
                             plain_number(product.return_rate_pct)),
            cost=format_html('<bdi class="money">{}</bdi>', money(product.cost_per_return)),
        )
    rows = waterfall_rows(
        result,
        vat_registered=account.vat_registered,
        fulfilment_method=listing.fulfilment_method,
        has_cost=has_cost,
        return_detail=return_detail,
    )

    # Unknown fees or a missing cost can only lower the profit, so the figures shown
    # are an upper bound: the card says "at most" and tones them down.
    fees_incomplete = "fees_incomplete" in result.warnings
    upper_bound = fees_incomplete or not has_cost
    if fees_incomplete and not has_cost:
        upper_note = _("before unknown fees and the missing cost")
    elif fees_incomplete:
        upper_note = _("before unknown fees")
    else:
        upper_note = _("before the missing product cost")

    # The split bar: what share of the price each deduction takes, and the profit.
    # Only drawn for a profit we fully know; with a loss the parts add up to more than
    # 100%, and with unknown parts the picture would look complete when it is not.
    price = result.price
    show_split = result.profit > 0 and price > 0 and not upper_bound
    if show_split:
        for row in rows:
            row["share"] = float(-row["amount"] / price * 100)
    profit_share = float(result.profit / price * 100) if show_split else 0

    warnings = list(result.warnings)
    if not has_cost:
        warnings.append("no_cost")
    status = profit_status(result, account.thin_margin_pct, has_cost)
    return {
        "price": price,
        "rows": rows,
        "profit": result.profit,
        "margin_pct": result.margin_pct,
        "roi_pct": result.roi_pct,
        "status": status,
        # Upper bound: the template shows "at most" and the note, in muted colours.
        "upper_bound": upper_bound,
        "upper_note": upper_note if upper_bound else "",
        "tone_class": "text-ink-soft" if upper_bound else STATUS_TEXT_CLASS.get(status, ""),
        "warnings": [WARNING_MESSAGES.get(code, code) for code in warnings],
        "verified_on": result.verified_on,
        "show_split": show_split,
        "profit_share": profit_share,
    }
