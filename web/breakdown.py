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
tells the seller where to enter it. On a profit card that hint is a link: a rate goes in
the settings page's "Your own fee rates", a fulfilment fee on the listing itself.
"""

from decimal import Decimal

from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from pricing.engine import Breakdown
from pricing.money import q
from pricing.status import is_upper_bound, profit_status
from web.links import fee_overrides_url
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
    "category_default_used": _(
        "We don't have a fee for this category on this fulfilment type, so the channel's "
        "default rate is used."
    ),
    "category_not_chosen": _(
        "No category chosen, so the channel's default fee rate is used. Choose the "
        "category for the exact fee."
    ),
    "shipping_unknown": _(
        "You ship this yourself, but no shipping cost is entered, so this profit leaves "
        "out what each order costs you to ship."
    ),
    "no_cost": _(
        "No product cost entered yet, so this profit leaves out what the product costs you."
    ),
}

# Where to enter a fee we do not know. Referral, fixed and payment fees can be set as
# the seller's own rates in Settings (AccountFeeOverride); a fulfilment fee only on the
# listing (Listing.fulfilment_fee_override), because overrides have no fulfilment field.
UNKNOWN_RATE_HINT = _("Unknown: add your rate in Settings")
UNKNOWN_FULFILMENT_HINT = _("Unknown: enter your fulfilment fee on the listing")
UNKNOWN_HINTS = {
    "referral": UNKNOWN_RATE_HINT,
    "fixed": UNKNOWN_RATE_HINT,
    "payment": UNKNOWN_RATE_HINT,
    "fulfilment": UNKNOWN_FULFILMENT_HINT,
}
NO_COST_HINT = _("No cost entered yet: add it under Costs")
SHIPPING_UNKNOWN_HINT = _("Unknown: add your shipping cost on the listing")
# Source text for a fee the channel does not charge (fee source "none"): self-ship
# fulfilment says why; a physical shop's referral/fixed/payment fees just say "Not charged".
NOT_CHARGED_HINT = _("Not charged")
NOT_CHARGED_FULFILMENT_HINT = _("Not charged: you ship it yourself")


# Text colour of the margin/ROI tiles per status. Literal class names, so Tailwind
# finds them in this file (a class built in the template would need a safelist).
STATUS_TEXT_CLASS = {"ok": "text-ok", "thin": "text-thin", "loss": "text-loss"}


def tone_class(status, upper_bound):
    """The text colour of a profit/margin figure (cards and dashboard rows).

    An upper bound ("at most": unknown fees or no cost) is muted; otherwise the colour
    of the status (none for nocost/unknown).
    """
    return "text-ink-soft" if upper_bound else STATUS_TEXT_CLASS.get(status, "")


def note_verified_on(breakdown):
    """The date the "Estimate" note may claim, or None.

    `breakdown.verified_on` is the date of the fee table behind the result. It only
    means something when at least one fee really came from that table. A physical shop
    or an "other" channel with every fee entered by the seller has no table fee, so the
    note must not say "fees verified on ..." and just reads "Estimate".
    """
    if "table" in breakdown.fee_sources.values():
        return breakdown.verified_on
    return None


def _row(key, label, amount, source="", source_label="", unknown=False, detail="",
         link=""):
    """One waterfall row. `amount` is what the seller pays, shown as a deduction.

    `link` (optional) turns the source text into a link, e.g. to where a missing fee
    can be entered.
    """
    return {
        "link": link,
        "key": key,
        "label": label,
        "amount": -amount,
        "source": source,
        "source_label": source_label,
        "unknown": unknown,
        "detail": detail,
        "swatch": f"var(--color-split-{key})",
    }


def _fee_row(key, label, amount, source, unknown_hints=None, hint_links=None):
    """A marketplace fee row; an unknown fee says so instead of showing 0.00.

    `unknown_hints` ({row key: text}) replaces the standard "where to enter it" hint,
    e.g. on the public calculator, which has no Settings page or listing.
    `hint_links` ({row key: url}) makes that hint a link (profit cards only).
    """
    if source == "unknown" and amount == ZERO:
        hint = (unknown_hints or {}).get(key, UNKNOWN_HINTS[key])
        return _row(key, label, amount, source="unknown", source_label=hint, unknown=True,
                    link=(hint_links or {}).get(key, ""))
    if source == "none":  # the channel does not charge it (self-ship, physical shop)
        hint = NOT_CHARGED_FULFILMENT_HINT if key == "fulfilment" else NOT_CHARGED_HINT
        return _row(key, label, amount, source="none", source_label=hint)
    return _row(key, label, amount, source=source)


def waterfall_rows(result: Breakdown, *, vat_registered, fulfilment_method, has_cost,
                   return_detail="", unknown_hints=None, hint_links=None,
                   hide_empty_extras=False):
    """The deduction rows between the sale price and the profit (see module docstring).

    hide_empty_extras=True leaves out the ads and returns rows when they are 0 (the
    public calculator, where they are optional extras); cards always show them.
    """
    sources = result.fee_sources
    rows = []

    if vat_registered:
        rows.append(_row("vat", _("VAT 15%"), result.output_vat))
    else:
        rows.append(_row("vat", _("No VAT registration: no output VAT"), ZERO))

    rows.append(_fee_row("referral", _("Referral fee"), result.referral_fee,
                         sources["referral"], unknown_hints, hint_links))
    # A fixed fee of 0 that is known (table) or not charged (none) is left out.
    if not (result.fixed_fee == ZERO and sources["fixed"] in ("table", "none")):
        rows.append(_fee_row("fixed", _("Fixed fee"), result.fixed_fee, sources["fixed"],
                             unknown_hints, hint_links))
    rows.append(_fee_row("payment", _("Payment fee"), result.payment_fee, sources["payment"],
                         unknown_hints, hint_links))
    method = FULFILMENT_SHORT.get(fulfilment_method, fulfilment_method)
    rows.append(_fee_row("fulfilment", _("Fulfilment fee · %(method)s") % {"method": method},
                         result.fulfilment_fee, sources["fulfilment"], unknown_hints, hint_links))
    if not vat_registered:
        rows.append(_row("feevat", _("VAT on fees (not reclaimable)"), result.fee_vat_cost))

    if has_cost:
        rows.append(_row("cost", _("Product cost (landed)"), result.landed_cost,
                         source="seller"))
    else:
        rows.append(_row("cost", _("Product cost (landed)"), result.landed_cost,
                         source="unknown", source_label=NO_COST_HINT, unknown=True))
    if "shipping_unknown" in result.warnings:
        # The seller ships it but has not entered the cost: an unknown row, with a link
        # to the listing form where it goes (hint_links["shipping"] on product cards).
        rows.append(_row("shipping", _("Your shipping"), result.own_shipping,
                         source="unknown", source_label=SHIPPING_UNKNOWN_HINT, unknown=True,
                         link=(hint_links or {}).get("shipping", "")))
    elif result.own_shipping:
        rows.append(_row("shipping", _("Your shipping"), result.own_shipping, source="seller"))
    if result.ad_cost or not hide_empty_extras:
        rows.append(_row("ads", _("Ads per unit sold"), result.ad_cost, source="seller"))
    if result.returns_cost or not hide_empty_extras:
        rows.append(_row("returns", _("Returns allowance"), result.returns_cost,
                         source=sources.get("returns", "seller"), detail=return_detail))
    return rows


def card_hint_links(listing):
    """Where a card's unknown fees can be entered: {row key: url}.

    Rates go in the settings page's "Your own fee rates" section; a fulfilment fee on
    this listing's edit form.
    """
    rates_url = fee_overrides_url()
    return {
        "referral": rates_url,
        "fixed": rates_url,
        "payment": rates_url,
        "fulfilment": reverse("listing_edit", args=[listing.pk]),
        "shipping": reverse("listing_edit", args=[listing.pk]),
    }


def card_context(listing, result: Breakdown, account, has_cost, actual_returns=None) -> dict:
    """Everything partials/breakdown_card.html needs for one listing.

    `actual_returns` = (refunded units, sold units) from the store's orders; the caller
    passes it only when the engine used the measured return rate (the card then says so).
    """
    product = listing.product
    return_rate_pct = product.return_rate_pct
    if result.fee_sources.get("returns") == "actual" and product.cost_per_return:
        # The engine used the measured rate; show that one, not the seller's own guess.
        return_rate_pct = q(result.returns_cost / product.cost_per_return * 100)
    return breakdown_context(
        result,
        vat_registered=account.vat_registered,
        fulfilment_method=listing.fulfilment_method,
        has_cost=has_cost,
        thin_margin_pct=account.thin_margin_pct,
        return_rate_pct=return_rate_pct,
        cost_per_return=product.cost_per_return,
        hint_links=card_hint_links(listing),
        actual_returns=actual_returns,
    )


def breakdown_context(result: Breakdown, *, vat_registered, fulfilment_method, has_cost,
                      thin_margin_pct, return_rate_pct=ZERO, cost_per_return=ZERO,
                      unknown_hints=None, hint_links=None,
                      hide_empty_extras=False, actual_returns=None) -> dict:
    """Everything a profit breakdown shows: rows, status, "at most" rules, split bar.

    Needs no Listing or Account, only plain values, so the product page's cards
    (card_context above) and the public calculator (web/views/calculators.py) present
    a Breakdown the same way and can never disagree.
    """
    return_detail = ""
    if return_rate_pct and cost_per_return:
        # e.g. "8% of sales × 25.00 SAR per return". The numbers sit in <bdi> so they
        # keep their order inside Arabic text.
        return_detail = format_html(
            _("{rate} of sales × {cost} SAR per return"),
            rate=format_html('<bdi class="money">{}%</bdi>', plain_number(return_rate_pct)),
            cost=format_html('<bdi class="money">{}</bdi>', money(cost_per_return)),
        )
    if actual_returns:
        refunded, sold = actual_returns
        actual_text = format_html(
            _("actual (from store), {refunded} of {sold} units returned"),
            refunded=format_html('<bdi class="money">{}</bdi>', refunded),
            sold=format_html('<bdi class="money">{}</bdi>', sold),
        )
        return_detail = (format_html("{} · {}", actual_text, return_detail)
                         if return_detail else actual_text)
    rows = waterfall_rows(
        result,
        vat_registered=vat_registered,
        fulfilment_method=fulfilment_method,
        has_cost=has_cost,
        return_detail=return_detail,
        unknown_hints=unknown_hints,
        hint_links=hint_links,
        hide_empty_extras=hide_empty_extras,
    )
    # Unknown fees or a missing cost can only lower the profit, so the figures shown
    # are an upper bound: the card says "at most" and tones them down.
    fees_incomplete = "fees_incomplete" in result.warnings
    shipping_unknown = "shipping_unknown" in result.warnings
    upper_bound = is_upper_bound(result, has_cost)
    missing = sum((fees_incomplete, not has_cost, shipping_unknown))
    if missing > 1 and shipping_unknown:
        upper_note = _("before the missing costs and fees")
    elif fees_incomplete and not has_cost:
        upper_note = _("before unknown fees and the missing cost")
    elif fees_incomplete:
        upper_note = _("before unknown fees")
    elif shipping_unknown:
        upper_note = _("before your shipping cost")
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
    status = profit_status(result, thin_margin_pct, has_cost)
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
        "tone_class": tone_class(status, upper_bound),
        "warnings": [WARNING_MESSAGES.get(code, code) for code in warnings],
        "verified_on": result.verified_on,  # table-sourced rows show it in their tag
        "note_verified_on": note_verified_on(result),  # the Estimate note: table fees only
        "show_split": show_split,
        "profit_share": profit_share,
    }
