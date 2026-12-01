"""The catalog: sales channels, their fee tables, and each seller's products.

Two kinds of models live here:

* GLOBAL (shared by everyone, no account): Channel, FeeSchedule, FulfilmentBand.
  These are the official fee tables we research and verify (source URL + date).
* SELLER-OWNED (inherit AccountOwned, so every query must be `for_account(...)`):
  AccountFeeOverride, Product, ProductCost, Listing, ActualFeeSummary.

Money is always DecimalField (never float). Percentages that feed the engine
(referral_pct, payment_pct) are stored as fractions: 0.15 means 15%.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import get_language

from accounts.models import AccountOwned
from pricing.money import q

# Decimal defaults (not int 0): a freshly created object keeps its Python default,
# and the engine needs Decimals.
ZERO = Decimal("0")


def _money(max_digits=10, **kwargs):
    """A money column in SAR (or in the cost's currency for ProductCost)."""
    return models.DecimalField(max_digits=max_digits, decimal_places=2, **kwargs)


def _fraction(**kwargs):
    """A percentage stored as a fraction, e.g. 0.1500 for 15%."""
    return models.DecimalField(max_digits=6, decimal_places=4, **kwargs)


# --- Global models ----------------------------------------------------------------------


class Channel(models.Model):
    """Where a seller sells: a marketplace, their own online store, or a physical shop.

    The 7 rows are created by the data migration in 0001_initial.
    """

    KIND_CHOICES = [
        ("marketplace", "Marketplace"),
        ("own_store", "Own online store"),
        ("physical", "Physical shop"),
    ]

    code = models.SlugField(unique=True)  # amazon_sa, noon, salla, zid, shopify, physical, other
    name_en = models.CharField(max_length=80)
    name_ar = models.CharField(max_length=80)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name_en

    @property
    def display_name(self):
        """The name in the language of the current page (Arabic on /ar/, else English)."""
        return in_current_language(self.name_ar, self.name_en)


def in_current_language(arabic, english):
    """Pick the Arabic or the English text for the active language, falling back to the other.

    Used for names a seller (or our seed data) may have entered in only one language.
    """
    if (get_language() or "").startswith("ar"):
        return arabic or english
    return english or arabic


# The fee fields a schedule may declare as gaps (FeeSchedule.gaps) and an override can fill.
GAP_FIELDS = ("referral", "payment", "fixed")


class FeeSchedule(models.Model):
    """One verified fee table: a channel, a category (blank = channel default),
    a fulfilment method (blank = any), from a given date.

    A new version of the fees is a NEW row with a later effective_from, so old
    calculations can still be explained.
    """

    channel = models.ForeignKey(Channel, on_delete=models.PROTECT, related_name="fee_schedules")
    category_code = models.SlugField(blank=True)  # blank = the channel's default
    category_name_en = models.CharField(max_length=120, blank=True)
    category_name_ar = models.CharField(max_length=120, blank=True)
    referral_pct = _fraction(null=True, blank=True)  # null = we do not know it
    min_referral_fee = _money(default=ZERO)
    fixed_fee = _money(default=ZERO)
    payment_pct = _fraction(null=True, blank=True)  # null = we do not know it
    fulfilment_method = models.CharField(max_length=30, blank=True)  # "fba", "self"...; blank=any
    effective_from = models.DateField()
    source_url = models.URLField(max_length=500, blank=True)  # blank only: physical/other
    verified_on = models.DateField()  # when we last checked them
    notes = models.TextField(blank=True)
    complete = models.BooleanField(default=False)  # False = some values are still unknown
    # The fees of an incomplete table that are unknown AND that a seller can supply as
    # their own rate: a list of "referral", "payment", "fixed" (see GAP_FIELDS). An
    # incomplete table with gaps becomes complete for a seller once every gap is covered
    # by their override or real fees; with no gaps (e.g. "some exceptions apply" on a
    # rate we do have) it can never be completed that way. Declared in the fee JSON,
    # never guessed from null values.
    gaps = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["channel", "category_code", "-effective_from"]

    def __str__(self):
        category = self.category_code or "default"
        return f"{self.channel.code} / {category} / {self.fulfilment_method or 'any'} " \
               f"from {self.effective_from}"


class FulfilmentBand(models.Model):
    """One row of a fulfilment price table: up to this weight and size, this fee (ex-VAT)."""

    schedule = models.ForeignKey(FeeSchedule, on_delete=models.CASCADE, related_name="bands")
    max_weight_g = models.PositiveIntegerField()
    max_longest_cm = models.DecimalField(max_digits=6, decimal_places=1)
    fee = _money()
    # Optional selling-price range (SAR, VAT-inclusive) for marketplaces that charge a
    # different fee below and above a price. The band applies when
    # min_price < price <= max_price; null = open-ended on that side.
    min_price = _money(null=True, blank=True)
    max_price = _money(null=True, blank=True)

    class Meta:
        ordering = ["fee"]

    def __str__(self):
        price = ""
        if self.min_price is not None or self.max_price is not None:
            price = f", price > {self.min_price or 0}" if self.min_price is not None else ""
            price += f", price <= {self.max_price}" if self.max_price is not None else ""
        return f"<= {self.max_weight_g} g, <= {self.max_longest_cm} cm{price}: {self.fee}"


# --- Seller-owned models ----------------------------------------------------------------


class SameAccountProductMixin:
    """Invariant: a row may only point at a Product of the SAME account.

    Without this, a bug could save account A's cost or listing against account B's
    product. We check in clean() (forms, admin) and again in save() (everything else).
    `self.product` is loaded through Django's plain base manager, so the account guard
    does not get in the way here.
    """

    def _check_product_account(self):
        if self.product_id is None or self.account_id is None:
            return  # the normal "field is required" checks report this
        if self.product.account_id != self.account_id:
            raise ValidationError({"product": "This product belongs to another account."})

    def clean(self):
        super().clean()
        self._check_product_account()

    def save(self, *args, **kwargs):
        self._check_product_account()
        super().save(*args, **kwargs)


class AccountFeeOverride(AccountOwned):
    """A seller's own fee values (e.g. a negotiated rate). Non-null fields replace the table.

    category_code blank = applies to the whole channel; a category-specific row wins.
    """

    channel = models.ForeignKey(Channel, on_delete=models.PROTECT)
    category_code = models.SlugField(blank=True)
    referral_pct = _fraction(null=True, blank=True)
    payment_pct = _fraction(null=True, blank=True)
    fixed_fee = _money(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "channel", "category_code"],
                name="uniq_fee_override_per_account_channel_category",
            ),
        ]

    def __str__(self):
        return f"{self.channel.code} / {self.category_code or 'all categories'}"


class Product(AccountOwned):
    """One thing the seller sells. Sizes feed the fulfilment bands."""

    SOURCE_CHOICES = [("manual", "Manual"), ("salla", "Salla")]

    name_en = models.CharField(max_length=200, blank=True)
    name_ar = models.CharField(max_length=200, blank=True)
    sku = models.CharField(max_length=64, blank=True)
    barcode = models.CharField(max_length=64, blank=True)
    brand = models.CharField(max_length=120, blank=True)
    model_number = models.CharField(max_length=120, blank=True)
    category_code = models.SlugField(blank=True)
    weight_g = models.PositiveIntegerField(null=True, blank=True)
    longest_cm = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    asin = models.CharField(max_length=20, blank=True)
    noon_sku = models.CharField(max_length=64, blank=True)
    # Per-unit ads and returns (used by the engine).
    ad_cost_per_unit = _money(default=ZERO)
    return_rate_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=ZERO,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    cost_per_return = _money(default=ZERO)
    # Where the product came from; Plan 2's Salla sync fills external_id.
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="manual")
    external_id = models.CharField(max_length=100, blank=True)
    # The store's own cost price (Salla "cost_price"). Only a SUGGESTION: it becomes a
    # ProductCost when the seller confirms it (web.views.products.CostConfirmSuggestedView).
    suggested_cost = _money(null=True, blank=True)
    suggested_cost_currency = models.CharField(max_length=3, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # SKUs are unique inside one account, but blank SKUs never clash.
            models.UniqueConstraint(
                fields=["account", "sku"], condition=~Q(sku=""),
                name="uniq_product_sku_per_account",
            ),
            # At least one of the two names.
            models.CheckConstraint(
                condition=~Q(name_en="") | ~Q(name_ar=""), name="product_has_a_name",
                violation_error_message="Enter an English or an Arabic name.",
            ),
            models.CheckConstraint(
                condition=Q(return_rate_pct__gte=0) & Q(return_rate_pct__lte=100),
                name="product_return_rate_0_to_100",
            ),
        ]

    def __str__(self):
        return self.name_en or self.name_ar

    @property
    def display_name(self):
        """The product name in the current page's language, or the other name if blank."""
        return in_current_language(self.name_ar, self.name_en)

    @property
    def current_cost(self):
        """The newest ProductCost (by effective_from, then id), or None.

        `self.costs` is a related manager, so this query is already limited to this product.
        """
        return self.costs.order_by("-effective_from", "-id").first()

    def cost_on(self, on):
        """The ProductCost in effect on date `on` (newest effective_from <= on), or None.

        Profit for a sale must use the cost that applied on that day, never a future one.
        If the costs were prefetched (prefetch_related("costs"), as the dashboard does for
        many products at once), they are searched in Python instead of with a new query.
        WARNING: that prefetch must hold ALL of this product's costs. Never prefetch a
        filtered subset into "costs" (Prefetch("costs", queryset=<filtered>) without
        to_attr): this method would then silently pick from the subset. Use to_attr
        for filtered lists, as ProductListView does with "costs_now".
        """
        prefetched = getattr(self, "_prefetched_objects_cache", {}).get("costs")
        if prefetched is not None:
            in_effect = [cost for cost in prefetched if cost.effective_from <= on]
            return max(in_effect, key=lambda c: (c.effective_from, c.id), default=None)
        return self.costs.filter(effective_from__lte=on).order_by("-effective_from", "-id").first()


class ProductCost(SameAccountProductMixin, AccountOwned):
    """What one unit cost, in the currency it was paid in. A new price = a new row."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="costs")
    purchase = _money(12)
    inbound_shipping = _money(12)
    customs = _money(12)
    packaging = _money(12)
    other = _money(12)
    currency = models.CharField(max_length=3, default="SAR")
    fx_rate_to_sar = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal("1"))
    vat_inclusive = models.BooleanField(default=False)
    effective_from = models.DateField()

    def __str__(self):
        return f"{self.product} cost from {self.effective_from}"

    @property
    def total(self):
        """The cost of one unit in the cost's own currency (all five parts added)."""
        return self.purchase + self.inbound_shipping + self.customs + self.packaging + self.other

    @property
    def total_sar(self):
        """What one unit cost in SAR AS PAID (VAT included if it was entered that way).

        This is NOT the landed cost: a VAT-registered seller reclaims the VAT in
        VAT-inclusive costs, so the engine's landed cost can be lower. For the landed
        cost use catalog.services.landed_cost_sar(). Each part is converted and rounded
        to the halala on its own, like catalog.services.to_cost_inputs().
        """
        rate = self.fx_rate_to_sar
        parts = (self.purchase, self.inbound_shipping, self.customs, self.packaging, self.other)
        return sum((q(part * rate) for part in parts), Decimal("0"))


class Listing(SameAccountProductMixin, AccountOwned):
    """One product offered on one channel at one price."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="listings")
    channel = models.ForeignKey(Channel, on_delete=models.PROTECT)
    price = _money(12)  # VAT-inclusive shelf price, SAR
    fulfilment_method = models.CharField(max_length=30, blank=True)
    category_code = models.SlugField(blank=True)  # blank = use the product's category
    fulfilment_fee_override = _money(null=True, blank=True)  # the seller's own number
    # What the seller pays to ship one order. None = not entered yet: when the seller
    # ships it, the profit is then only "at most" (catalog.services.shipping_for_engine).
    # 0 is a real answer (e.g. the customer pays shipping).
    own_shipping = _money(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "channel"], name="uniq_listing_per_channel"),
        ]

    def __str__(self):
        return f"{self.product} on {self.channel}"


class ActualFeeSummary(SameAccountProductMixin, AccountOwned):
    """Real per-unit fees for a product on a channel over a period, from the seller's reports.

    A null amount means "no actual value for this component". Filled later by Plan 2
    (Salla) and Project 2 (Amazon SP-API); this plan only stores and uses them.
    """

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="actual_fees")
    channel = models.ForeignKey(Channel, on_delete=models.PROTECT)
    period_start = models.DateField()
    period_end = models.DateField()
    units = models.PositiveIntegerField()
    referral_per_unit = _money(null=True, blank=True)
    fixed_per_unit = _money(null=True, blank=True)
    payment_per_unit = _money(null=True, blank=True)
    fulfilment_per_unit = _money(null=True, blank=True)

    def __str__(self):
        return f"{self.product} on {self.channel.code}, {self.period_start}..{self.period_end}"
