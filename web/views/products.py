"""Products, their costs and their channel listings (list, create, edit, delete).

Tenant safety: every view needs a logged-in seller (AccountRequiredMixin) and loads
objects ONLY with get_owned_or_404(..., account=request.account, pk=pk), so another
seller's id answers 404, exactly like an id that does not exist. New rows get their
account (and product) from the server, never from POST data.

HTMX on the product page
------------------------
The cost and listing forms sit inline on the product page and post with HTMX. The same
URLs also work without JavaScript (normal form posts and full pages), and without HTMX
a successful POST redirects back to the product page (post/redirect/get).

    request                    success                          validation error
    -------------------------  -------------------------------  -------------------------
    HTMX POST (HX-Request)     200 + the updated section;       200 + the form partial
                               HX-Retarget "#costs-section" or  with its errors; the form
                               "#listings-section", HX-Reswap   replaces itself
                               outerHTML; the success message   (hx-target="this")
                               comes along as an out-of-band
                               swap into #messages
    normal POST                302 to the product page          200 + full page with errors

Why errors answer 200 and not 422: htmx 2 does not swap 4xx responses unless it is
configured to, and keeping the default means one less thing to configure and explain.
The section ids stay the same in every response, so the page can be swapped repeatedly.
"""

import copy
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Exists, F, Func, OuterRef, Prefetch, Q, Value
from django.db.models.functions import Coalesce, NullIf
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import ListView

from accounts.mixins import AccountRequiredMixin, get_owned_or_404
from catalog.models import Channel, Listing, Product, ProductCost
from catalog.services import create_product, landed_cost_sar, listing_breakdown
from catalog.text import ARABIC_FROM, ARABIC_TO, fold_arabic
from integrations.services import ORDER_CHANNELS, return_counts, sales_summary
from web.breakdown import card_context
from web.forms import (
    DUPLICATE_CHANNEL,
    DUPLICATE_SKU,
    FULFILMENT_CHOICES,
    ListingForm,
    ProductCostForm,
    ProductForm,
    ProductQuickForm,
    TargetForm,
    plain_decimal,
)
from web.views.common import category_labels, save_or_duplicate_error
from web.views.htmx import is_htmx, section_response, vary_on_htmx
from web.views.market import market_context

# The ids of the two swappable sections on the product page (see the module docstring).
COSTS_SECTION = "costs-section"
LISTINGS_SECTION = "listings-section"


# --- Helpers (shared ones live in web/views/htmx.py and web/views/common.py) ----------


def new_cost_form(request, product, data=None):
    """A cost form whose instance already carries the account and the product."""
    instance = ProductCost(account=request.account, product=product)
    # Salla's suggested cost pre-fills the purchase price, so it can be edited first.
    initial = {"purchase": product.suggested_cost} if product.suggested_cost is not None else {}
    return ProductCostForm(data=data, instance=instance, initial=initial, auto_id="cost-%s")


def edit_cost_form(cost, data=None):
    """The form for a saved cost (loaded with get_owned_or_404, so the account and
    product on it are already the seller's own)."""
    form = ProductCostForm(data=data, instance=cost, auto_id=f"cost-{cost.pk}-%s")
    # The edit form appears above the history: put the keyboard focus in it
    # (htmx focuses an element with autofocus after the swap).
    form.fields["purchase"].widget.attrs["autofocus"] = True
    return form


def listing_form(request, product, data=None, instance=None):
    """A listing form; a new listing gets the account and product from the server."""
    if instance is None:
        instance = Listing(account=request.account, product=product)
        auto_id = "new-listing-%s"
    else:
        auto_id = f"listing-{instance.pk}-%s"  # unique ids when several forms are on the page
    form = ListingForm(data=data, instance=instance, auto_id=auto_id,
                       account=request.account, product=product)
    if instance.pk:
        # The edit form replaces the listing card; put the keyboard focus in it
        # (htmx focuses an element with autofocus after the swap).
        form.fields["price"].widget.attrs["autofocus"] = True
    return form


def costs_context(request, product, form=None):
    """Everything partials/cost_section.html needs."""
    today = timezone.localdate()
    in_effect = product.cost_on(today)  # the cost the profit engine uses today
    history = list(product.costs.order_by("-effective_from", "-id"))
    for cost in history:
        cost.is_upcoming = cost.effective_from > today
        cost.is_in_effect = in_effect is not None and cost.pk == in_effect.pk
    landed = landed_cost_sar(in_effect, request.account.vat_registered)
    paid = in_effect.total_sar if in_effect else None
    # The product's own category (not channel-specific): the name from any fee table.
    labels = {code: label for (_channel, code), label in category_labels().items()}
    return {
        "product": product,
        "product_category_label": labels.get(product.category_code, product.category_code),
        "cost_in_effect": in_effect,
        # Landed cost exactly as the profit engine counts it (VAT reclaimed if registered).
        "landed_cost_sar": landed,
        # What was paid in SAR; shown as a second line only when it differs.
        "paid_sar": paid if paid != landed else None,
        "cost_history": history,
        "cost_form": form or new_cost_form(request, product),
        "inline": True,
        # Salla's cost price, shown as "Use it?" until the seller confirms (or edits) it.
        "suggested_cost": product.suggested_cost,
    }


def target_form(request, listing, data=None):
    """The inline "what price do I need?" form of one listing card.

    It starts at the seller's own target margin (Account.target_margin_pct, default 20%).
    """
    # plain_decimal: the box shows "20", not "20.00" (it is a percentage, not money).
    initial = {"kind": "margin_pct", "value": plain_decimal(request.account.target_margin_pct)}
    return TargetForm(data=data, initial=initial, auto_id=f"target-{listing.pk}-%s")


# The "Real sales" block looks at this many days of synced orders.
REAL_SALES_DAYS = 30


def real_sales_context(request, listing, has_cost, today):
    """The card's "Real sales (last 30 days)" block, or None.

    Only for a listing on a channel whose orders we sync (Salla) that really sold
    something. The profit shown is the normal profit engine at the average real price,
    so it follows the same "at most" rules as the rest of the card.
    """
    if listing.channel.code not in ORDER_CHANNELS:
        return None
    summary = sales_summary(request.account, listing.product, listing.channel,
                            today - timedelta(days=REAL_SALES_DAYS))
    if summary.avg_price_vat_incl is None:  # nothing sold (or everything refunded)
        return None
    at_real_price = copy.copy(listing)  # same listing, priced at what customers really paid
    at_real_price.price = summary.avg_price_vat_incl
    card = card_context(at_real_price, listing_breakdown(at_real_price, on=today),
                        request.account, has_cost)
    return {
        "units": summary.net_units,
        "avg_price": summary.avg_price_vat_incl,
        "profit": card["profit"],
        "upper_bound": card["upper_bound"],
        "upper_note": card["upper_note"],
        "tone_class": card["tone_class"],
        "status": card["status"],
    }


def listings_context(request, product, form=None):
    """Everything partials/listing_section.html needs, including each profit card.

    Each listing's fees are resolved ONCE (inside listing_breakdown), and the card is
    built from that single Breakdown, so the query count grows per listing, never per
    fee row.
    """
    listings = list(
        product.listings.select_related("channel", "account").order_by("channel_id")
    )
    # Readable names for each listing's fulfilment method and category.
    fulfilment_names = dict(FULFILMENT_CHOICES)
    category_names = category_labels({listing.channel_id for listing in listings})
    today = timezone.localdate()
    has_cost = product.cost_on(today) is not None
    for listing in listings:
        listing.fulfilment_label = fulfilment_names.get(
            listing.fulfilment_method, listing.fulfilment_method
        )
        code = listing.category_code
        listing.category_label = category_names.get((listing.channel_id, code), code)
        # The profit card (partials/breakdown_card.html) and its target-price form.
        result = listing_breakdown(listing, on=today)
        actual_returns = None
        if result.fee_sources.get("returns") == "actual":
            actual_returns = return_counts(request.account, product, listing.channel, today)
        listing.card = card_context(listing, result, request.account, has_cost,
                                    actual_returns=actual_returns)
        listing.real_sales = real_sales_context(request, listing, has_cost, today)
        listing.target_form = target_form(request, listing)
        listing.target = None  # filled in by the target view when it renders the page
    return {
        "product": product,
        "listings": listings,
        "listing_form": form or listing_form(request, product),
        "inline": True,
    }


# --- Products ---------------------------------------------------------------------------


class ProductListView(AccountRequiredMixin, ListView):
    """The seller's products, searchable and filterable: name, SKU, landed cost, channels.

    Query parameters (all optional, all shown in the page's controls):
      q        search text: names (Arabic letter forms match each other), SKU, barcode,
               brand, ASIN and noon SKU
      channel  only products listed on this channel (a channel code such as "noon")
      source   "salla" or "manual"
      nocost   "1": only products with no cost in effect today
      sort     "newest" (default), "name" or "sku"
    On an HTMX request only the results block is returned (search as you type).
    """

    template_name = "products/list.html"
    context_object_name = "products"
    paginate_by = 25
    SORTS = ("newest", "name", "sku")

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        if is_htmx(request):
            # The filter form swaps only the results (the controls stay as they are).
            response.template_name = "partials/product_results.html"
        return vary_on_htmx(response)

    # --- what the query parameters mean ---------------------------------------------

    def search_term(self):
        return self.request.GET.get("q", "").strip()[:100]

    def channel_filter(self):
        code = self.request.GET.get("channel", "")
        if code and Channel.objects.filter(code=code).exists():
            return code
        return ""

    def source_filter(self):
        """?source=salla or ?source=manual; anything else shows every product."""
        source = self.request.GET.get("source", "")
        return source if source in ("salla", "manual") else ""

    def no_cost_filter(self):
        return self.request.GET.get("nocost") == "1"

    def sort_key(self):
        key = self.request.GET.get("sort", "")
        return key if key in self.SORTS else "newest"

    # --- the queryset ----------------------------------------------------------------

    def get_queryset(self):
        account = self.request.account
        today = timezone.localdate()
        # Costs already in effect, newest first: the first one is "today's cost".
        # (A cost dated in the future must not count yet, same rule as the engine.)
        costs_in_effect = (
            ProductCost.objects.for_account(account)
            .filter(effective_from__lte=today)
            .order_by("-effective_from", "-id")
        )
        products = Product.objects.for_account(account)
        products = self.apply_search(products)
        if self.channel_filter():
            products = products.filter(Exists(
                Listing.objects.for_account(account).filter(
                    product=OuterRef("pk"), channel__code=self.channel_filter())
            ))
        if self.source_filter():
            products = products.filter(source=self.source_filter())
        if self.no_cost_filter():
            products = products.filter(~Exists(
                ProductCost.objects.for_account(account).filter(
                    product=OuterRef("pk"), effective_from__lte=today)
            ))
        return (
            products
            .annotate(channel_count=Count("listings"))
            .prefetch_related(
                Prefetch("costs", queryset=costs_in_effect, to_attr="costs_now"),
                Prefetch("listings",
                         queryset=Listing.objects.for_account(account)
                         .select_related("channel").order_by("channel_id"),
                         to_attr="listings_now"),
            )
            .order_by(*self.order_fields())
        )

    def apply_search(self, products):
        """Match the search text against the name, SKU and codes. Arabic letter forms are
        folded on both sides (see catalog/text.py), so "احمد" finds "أحمد"."""
        term = self.search_term()
        if not term:
            return products
        # The stored Arabic name with the same letter folding, done by the database.
        folded_name = Func(F("name_ar"), Value(ARABIC_FROM), Value(ARABIC_TO),
                           function="TRANSLATE")
        products = products.annotate(name_ar_folded=folded_name)
        return products.filter(
            Q(name_en__icontains=term)
            | Q(name_ar__icontains=term)
            | Q(name_ar_folded__icontains=fold_arabic(term))
            | Q(sku__icontains=term)
            | Q(barcode__icontains=term)
            | Q(brand__icontains=term)
            | Q(asin__icontains=term)
            | Q(noon_sku__icontains=term)
        )

    def order_fields(self):
        key = self.sort_key()
        if key == "name":
            # The English name, or the Arabic one when there is no English name.
            return [Coalesce(NullIf("name_en", Value("")), "name_ar"), "id"]
        if key == "sku":
            return ["sku", "id"]
        return ["-created_at", "-id"]

    # --- the page ----------------------------------------------------------------------

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.request.account
        context["source"] = self.source_filter()
        context["channel"] = self.channel_filter()
        context["search_term"] = self.search_term()
        context["no_cost"] = self.no_cost_filter()
        context["sort"] = self.sort_key()
        context["channels"] = Channel.objects.order_by("id")
        context["total_count"] = Product.objects.for_account(account).count()
        # The filters are kept when the user moves to another page.
        keep = self.request.GET.copy()
        keep.pop("page", None)
        context["filter_query"] = keep.urlencode()
        context["has_filters"] = bool(
            context["search_term"] or context["channel"] or context["source"]
            or context["no_cost"] or context["sort"] != "newest"
        )
        # The source filter only appears once some product comes from a store.
        context["has_salla_products"] = (
            context["source"] == "salla"
            or Product.objects.for_account(account).filter(source="salla").exists()
        )
        products = list(context["products"])  # this page only (25 rows)
        for product in products:
            cost = product.costs_now[0] if product.costs_now else None
            product.landed_cost_sar = landed_cost_sar(cost, account.vat_registered)
        context["products"] = products
        return context


class ProductCreateView(AccountRequiredMixin, View):
    """Quick add: name, SKU and the channels with their prices. Details come later."""

    template_name = "products/quick_add.html"

    def get(self, request):
        form = ProductQuickForm(account=request.account)
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = ProductQuickForm(request.POST, account=request.account)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        product = create_product(
            request.account,
            values=form.product_values(),
            listing_prices=form.listing_prices(),
        )
        messages.success(request, _("Product added. Now add its cost, and the details you "
                                    "need for the profit."))
        return redirect("product_detail", pk=product.pk)


class ProductDetailView(AccountRequiredMixin, View):
    """The product page: details, costs (with history) and listings, with inline forms."""

    def get(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        context = {
            **costs_context(request, product),
            **listings_context(request, product),
            **market_context(request, product),
        }
        return render(request, "products/detail.html", context)


class ProductEditView(AccountRequiredMixin, View):
    template_name = "products/form.html"

    def get(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        form = ProductForm(instance=product, account=request.account)
        return render(request, self.template_name, {"form": form, "product": product})

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        form = ProductForm(request.POST, instance=product, account=request.account)
        if not form.is_valid() or not save_or_duplicate_error(form, "sku", DUPLICATE_SKU):
            return render(request, self.template_name, {"form": form, "product": product})
        messages.success(request, _("Product saved."))
        return redirect("product_detail", pk=product.pk)


class ProductDeleteView(AccountRequiredMixin, View):
    """GET shows a confirmation page; only POST deletes (with its costs and listings)."""

    def get(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        context = {
            "title": _("Delete this product?"),
            "object_name": product.display_name,
            "consequence": _("Its %(costs)d cost entries and %(listings)d channel listings "
                             "will be deleted too. This cannot be undone.")
            % {"costs": product.costs.count(), "listings": product.listings.count()},
            "confirm_label": _("Delete product"),
            "cancel_url": reverse("product_detail", args=[product.pk]),
        }
        return render(request, "products/confirm_delete.html", context)

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        name = product.display_name
        product.delete()
        messages.success(request, _("“%(name)s” was deleted.") % {"name": name})
        return redirect("product_list")


# --- Costs ------------------------------------------------------------------------------


class CostCreateView(AccountRequiredMixin, View):
    """Add a new dated cost. Inline on the product page (HTMX) or as its own page."""

    def get(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        return self._form_response(request, product, new_cost_form(request, product))

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        form = new_cost_form(request, product, data=request.POST)
        if not form.is_valid():
            return self._form_response(request, product, form)
        form.save()
        if product.suggested_cost is not None:  # the seller has answered the suggestion
            product.suggested_cost = None
            product.suggested_cost_currency = ""
            product.save(update_fields=["suggested_cost", "suggested_cost_currency"])
        messages.success(request, _("Cost saved. Earlier costs are kept in the history."))
        if is_htmx(request):
            return section_response(request, "partials/cost_section.html",
                                    costs_context(request, product), COSTS_SECTION)
        return redirect("product_detail", pk=product.pk)

    def _form_response(self, request, product, form):
        context = {"product": product, "cost_form": form, "inline": is_htmx(request)}
        if is_htmx(request):
            return vary_on_htmx(render(request, "partials/cost_form.html", context))
        context.update(title=_("Add a cost"), partial="partials/cost_form.html")
        return vary_on_htmx(render(request, "products/subform.html", context))


class CostConfirmSuggestedView(AccountRequiredMixin, View):
    """Turn Salla's suggested cost price into a real cost (purchase = the suggestion,
    starting today) and clear the suggestion. POST only. Editing the number first goes
    through the normal cost form, which is pre-filled with the suggestion."""

    http_method_names = ["post"]

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        if product.suggested_cost is not None:
            ProductCost.objects.create(
                account=request.account, product=product,
                purchase=product.suggested_cost,
                inbound_shipping=0, customs=0, packaging=0, other=0,
                currency=product.suggested_cost_currency or "SAR",
                effective_from=timezone.localdate(),
            )
            product.suggested_cost = None
            product.suggested_cost_currency = ""
            product.save(update_fields=["suggested_cost", "suggested_cost_currency"])
            messages.success(request, _("Cost saved. Earlier costs are kept in the history."))
        if is_htmx(request):
            return section_response(request, "partials/cost_section.html",
                                    costs_context(request, product), COSTS_SECTION)
        return redirect("product_detail", pk=product.pk)


class CostEditView(AccountRequiredMixin, View):
    """Correct a saved cost (a typo, a wrong rate). Same HTMX pattern as the listing edit."""

    def get(self, request, pk):
        cost = get_owned_or_404(ProductCost, account=request.account, pk=pk)
        return self._form_response(request, cost, edit_cost_form(cost))

    def post(self, request, pk):
        cost = get_owned_or_404(ProductCost, account=request.account, pk=pk)
        form = edit_cost_form(cost, data=request.POST)
        if not form.is_valid():
            return self._form_response(request, cost, form)
        form.save()
        messages.success(request, _("Cost saved."))
        if is_htmx(request):
            return section_response(request, "partials/cost_section.html",
                                    costs_context(request, cost.product), COSTS_SECTION)
        return redirect("product_detail", pk=cost.product_id)

    def _form_response(self, request, cost, form):
        context = {"product": cost.product, "cost": cost, "cost_form": form,
                   "inline": is_htmx(request)}
        if is_htmx(request):
            return vary_on_htmx(render(request, "partials/cost_form.html", context))
        context.update(title=_("Edit cost"), partial="partials/cost_form.html")
        return vary_on_htmx(render(request, "products/subform.html", context))


class CostDeleteView(AccountRequiredMixin, View):
    """GET shows a confirmation page; POST deletes. HTMX asks with hx-confirm first.

    Profit then uses the previous cost again (Product.cost_on picks the latest cost that
    has started), or shows "Cost missing" if it was the only one.
    """

    def get(self, request, pk):
        cost = get_owned_or_404(ProductCost, account=request.account, pk=pk)
        context = {
            "title": _("Delete this cost?"),
            "object_name": _("Cost from %(date)s")
            % {"date": date_format(cost.effective_from, "j M Y")},
            "consequence": _("Profit will use the previous cost again. This cannot be undone."),
            "confirm_label": _("Delete cost"),
            "cancel_url": reverse("product_detail", args=[cost.product_id]),
        }
        return render(request, "products/confirm_delete.html", context)

    def post(self, request, pk):
        cost = get_owned_or_404(ProductCost, account=request.account, pk=pk)
        product = cost.product
        cost.delete()
        messages.success(request, _("Cost deleted."))
        if is_htmx(request):
            return section_response(request, "partials/cost_section.html",
                                    costs_context(request, product), COSTS_SECTION)
        return redirect("product_detail", pk=product.pk)


# --- Listings ---------------------------------------------------------------------------


class ListingFormMixin:
    """Shared rendering for the add and edit listing views."""

    def form_response(self, request, product, form, listing=None):
        context = {"product": product, "listing_form": form, "listing": listing,
                   "inline": is_htmx(request)}
        if is_htmx(request):
            return vary_on_htmx(render(request, "partials/listing_form.html", context))
        title = _("Edit listing") if listing else _("Add a channel")
        context.update(title=title, partial="partials/listing_form.html")
        return vary_on_htmx(render(request, "products/subform.html", context))

    def saved(self, request, product):
        if is_htmx(request):
            return section_response(request, "partials/listing_section.html",
                                    listings_context(request, product), LISTINGS_SECTION)
        return redirect("product_detail", pk=product.pk)


class ListingCreateView(AccountRequiredMixin, ListingFormMixin, View):
    def get(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        return self.form_response(request, product, listing_form(request, product))

    def post(self, request, pk):
        product = get_owned_or_404(Product, account=request.account, pk=pk)
        form = listing_form(request, product, data=request.POST)
        listing = None
        if form.is_valid():
            listing = save_or_duplicate_error(form, "channel", DUPLICATE_CHANNEL)
        if listing is None:
            return self.form_response(request, product, form)
        messages.success(request, _("Listed on %(channel)s.")
                         % {"channel": listing.channel.display_name})
        return self.saved(request, product)


class ListingEditView(AccountRequiredMixin, ListingFormMixin, View):
    def get(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        form = listing_form(request, listing.product, instance=listing)
        return self.form_response(request, listing.product, form, listing)

    def post(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        form = listing_form(request, listing.product, data=request.POST, instance=listing)
        if not form.is_valid() or not save_or_duplicate_error(form, "channel", DUPLICATE_CHANNEL):
            return self.form_response(request, listing.product, form, listing)
        messages.success(request, _("Listing saved."))
        return self.saved(request, listing.product)


class ListingDeleteView(AccountRequiredMixin, View):
    """GET shows a confirmation page; POST deletes. HTMX asks with hx-confirm first."""

    def get(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        context = {
            "title": _("Remove this listing?"),
            "object_name": _("%(product)s on %(channel)s") % {
                "product": listing.product.display_name,
                "channel": listing.channel.display_name,
            },
            "consequence": _("The product and its costs stay. Only this channel listing "
                             "is removed."),
            "confirm_label": _("Remove listing"),
            "cancel_url": reverse("product_detail", args=[listing.product_id]),
        }
        return render(request, "products/confirm_delete.html", context)

    def post(self, request, pk):
        listing = get_owned_or_404(Listing, account=request.account, pk=pk)
        product, channel_name = listing.product, listing.channel.display_name
        listing.delete()
        messages.success(request, _("Removed from %(channel)s.") % {"channel": channel_name})
        if is_htmx(request):
            return section_response(request, "partials/listing_section.html",
                                    listings_context(request, product), LISTINGS_SECTION)
        return redirect("product_detail", pk=product.pk)

