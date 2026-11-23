"""Market check: competitor offers found for a seller's products.

Everything here is seller-owned (inherits AccountOwned) except SearchBudgetDay, which
is a global counter of how many searches we ran today (no seller data in it).
Invariant: offers, confirmations and rejections are per account, never pooled.
"""

from django.db import models

from accounts.models import AccountOwned
from catalog.models import Listing, Product, SameAccountProductMixin, _money

# A confirmed offer counts toward a verdict only if it was seen this recently.
FRESH_DAYS = 14
# A product is due for the weekly check when its last successful check is older than this.
RECHECK_DAYS = 7

PLATFORM_CHOICES = [
    ("amazon_sa", "Amazon.sa"),
    ("noon", "Noon"),
    ("salla", "Salla"),
    ("zid", "Zid"),
    ("shopify", "Shopify"),
    ("instagram", "Instagram"),
    ("tiktok", "TikTok"),
    ("web", "Web"),
]


class CompetitorOffer(SameAccountProductMixin, AccountOwned):
    """A competitor's offer for one of the seller's products (found by search)."""

    STATUS_CHOICES = [("pending", "Pending"), ("confirmed", "Confirmed"), ("rejected", "Rejected")]

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="competitor_offers")
    url = models.CharField(max_length=500)  # normalised by ai.validation.normalise_url
    domain = models.CharField(max_length=200)
    platform = models.CharField(max_length=20, choices=PLATFORM_CHOICES)
    store_name = models.CharField(max_length=200, blank=True)
    title = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    latest_price = _money(12)  # SAR, VAT-inclusive shelf price, delivery not included
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "url"], name="uniq_offer_url_per_product"),
        ]

    def __str__(self):
        return f"{self.store_name or self.domain}: {self.latest_price}"


class OfferPrice(AccountOwned):
    """One price observation of an offer (the price history)."""

    offer = models.ForeignKey(CompetitorOffer, on_delete=models.CASCADE, related_name="prices")
    price = _money(12)
    seen_at = models.DateTimeField()

    def __str__(self):
        return f"{self.price} at {self.seen_at:%Y-%m-%d}"


class MarketCheck(SameAccountProductMixin, AccountOwned):
    """The log of one search run for one product. Never stores raw model output."""

    TRIGGER_CHOICES = [("manual", "Manual"), ("weekly", "Weekly")]
    STATUS_CHOICES = [
        ("done", "Done"),
        ("failed", "Failed"),
        ("skipped_budget", "Skipped (budget)"),
    ]

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="market_checks"
    )
    trigger = models.CharField(max_length=10, choices=TRIGGER_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    found = models.PositiveIntegerField(default=0)
    kept = models.PositiveIntegerField(default=0)
    dropped = models.PositiveIntegerField(default=0)
    provider = models.CharField(max_length=40)
    model = models.CharField(max_length=80, blank=True)
    error_code = models.CharField(max_length=40, blank=True)

    def __str__(self):
        return f"{self.product} {self.trigger} check: {self.status}"


class PriceAlertDismissal(AccountOwned):
    """The seller dismissed the "someone is cheaper" alert for this listing.

    The alert comes back only if the cheapest offer drops below `cheapest_at_dismissal`.
    """

    listing = models.OneToOneField(
        Listing, on_delete=models.CASCADE, related_name="market_dismissal"
    )
    cheapest_at_dismissal = _money(12)
    created_at = models.DateTimeField(auto_now_add=True)


class SearchBudgetDay(models.Model):
    """GLOBAL (not account data): how many provider searches we ran on one Riyadh day."""

    day = models.DateField(unique=True)
    used = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.day}: {self.used}"
