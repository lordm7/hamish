"""Shop connections and synced order lines.

Privacy rule (PDPL): we never store end-customer data. OrderLine has no customer
fields at all (a test scans the field names), and WebhookDelivery keeps no payload.
"""

from django.db import models

from accounts.models import AccountOwned
from catalog.models import Channel, Product, SameAccountProductMixin, _money
from integrations.crypto import EncryptedTextField

PROVIDER_CHOICES = [("salla", "Salla")]

# The demo seller (seed_demo) gets a make-believe connection whose merchant id starts
# with this. It has no real store behind it, so nothing may ever call Salla for it.
DEMO_MERCHANT_PREFIX = "DEMO-"


class StoreConnection(AccountOwned):
    """One seller's connection to one store (read-only access)."""

    STATUS_CHOICES = [
        ("active", "Active"),
        ("needs_reauth", "Needs reconnecting"),
        ("disconnected", "Disconnected"),
    ]

    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    merchant_id = models.CharField(max_length=64)
    store_name = models.CharField(max_length=200, blank=True)
    store_domain = models.CharField(max_length=200, blank=True)
    access_token = EncryptedTextField(blank=True)
    refresh_token = EncryptedTextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    scopes = models.CharField(max_length=500, blank=True)
    # Salla prices usually include VAT; the seller can switch this off per connection.
    prices_include_vat = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "provider"], name="uniq_connection_per_account"
            ),
            # One Hamish account per store: the same shop cannot feed two accounts.
            models.UniqueConstraint(
                fields=["provider", "merchant_id"], name="uniq_connection_per_store"
            ),
        ]

    @property
    def is_demo(self):
        """True for the seed_demo connection: it must never reach the network."""
        return self.merchant_id.startswith(DEMO_MERCHANT_PREFIX)

    def __str__(self):
        return f"{self.provider}:{self.merchant_id}"


class OrderLine(SameAccountProductMixin, AccountOwned):
    """One line of an order (a product, a quantity, a price). No customer fields, ever."""

    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    external_order_id = models.CharField(max_length=64)
    external_item_id = models.CharField(max_length=64)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL)
    channel = models.ForeignKey(Channel, on_delete=models.PROTECT)
    ordered_on = models.DateField()
    status = models.CharField(max_length=40, blank=True)
    quantity = models.PositiveIntegerField(default=1)
    refunded_quantity = models.PositiveIntegerField(default=0)
    unit_price_ex_vat = _money(12)
    unit_discount_ex_vat = _money(12, default=0)
    cod_fee_share = _money(12, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "provider", "external_order_id", "external_item_id"],
                name="uniq_order_line",
            ),
        ]

    def __str__(self):
        return f"{self.provider} order {self.external_order_id} item {self.external_item_id}"


class WebhookDelivery(models.Model):
    """A log of webhooks received. NOT account-owned: it arrives before we know the
    account. It stores no payload, only what is needed to debug."""

    STATUS_CHOICES = [("processed", "Processed"), ("ignored", "Ignored"), ("failed", "Failed")]

    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    event = models.CharField(max_length=100)
    merchant_id = models.CharField(max_length=64, blank=True)
    resource_id = models.CharField(max_length=64, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    error = models.TextField(blank=True)

    def __str__(self):
        return f"{self.provider} {self.event} ({self.status})"
