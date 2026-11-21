"""Admin for the catalog.

Global fee tables (Channel, FeeSchedule) use the plain ModelAdmin. Seller-owned models
use AccountOwnedAdmin, which reads with `.unscoped()` (staff see every seller).
No list_filter on foreign keys to seller-owned models: the filter would list every
seller's rows and bypass the account guard.
"""

from django.contrib import admin
from django.db import models

from accounts.admin import AccountOwnedAdmin

from .models import (
    AccountFeeOverride,
    ActualFeeSummary,
    Channel,
    FeeSchedule,
    FulfilmentBand,
    Listing,
    Product,
    ProductCost,
)


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = ("code", "name_en", "name_ar", "kind")


class FulfilmentBandInline(admin.TabularInline):
    model = FulfilmentBand
    extra = 1


@admin.register(FeeSchedule)
class FeeScheduleAdmin(admin.ModelAdmin):
    list_display = (
        "channel", "category_code", "fulfilment_method", "referral_pct",
        "effective_from", "verified_on", "complete",
    )
    list_filter = ("channel", "complete")
    search_fields = ("category_code", "category_name_en", "category_name_ar")
    inlines = [FulfilmentBandInline]
    # Fee sources are https pages. Saying so silences Django 5.2's warning about the
    # default scheme changing in 6.0. (The FORMS_URLFIELD_ASSUME_HTTPS setting would
    # also work, but that setting is itself deprecated.)
    formfield_overrides = {models.URLField: {"assume_scheme": "https"}}


@admin.register(AccountFeeOverride)
class AccountFeeOverrideAdmin(AccountOwnedAdmin):
    list_display = ("account", "channel", "category_code", "referral_pct", "payment_pct",
                    "fixed_fee")
    list_filter = ("channel",)


@admin.register(Product)
class ProductAdmin(AccountOwnedAdmin):
    list_display = ("__str__", "account", "sku", "category_code", "source", "created_at")
    search_fields = ("name_en", "name_ar", "sku", "barcode", "asin")


@admin.register(ProductCost)
class ProductCostAdmin(AccountOwnedAdmin):
    list_display = ("product", "account", "purchase", "currency", "effective_from")


@admin.register(Listing)
class ListingAdmin(AccountOwnedAdmin):
    list_display = ("product", "account", "channel", "price", "fulfilment_method")
    list_filter = ("channel",)


@admin.register(ActualFeeSummary)
class ActualFeeSummaryAdmin(AccountOwnedAdmin):
    list_display = ("product", "account", "channel", "period_start", "period_end", "units")
    list_filter = ("channel",)
