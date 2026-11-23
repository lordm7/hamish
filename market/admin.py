from django.contrib import admin

from accounts.admin import AccountOwnedAdmin

from .models import CompetitorOffer, MarketCheck, OfferPrice, PriceAlertDismissal, SearchBudgetDay


class ReadOnlyMixin:
    """Staff can look at market data but not edit it."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CompetitorOffer)
class CompetitorOfferAdmin(ReadOnlyMixin, AccountOwnedAdmin):
    list_display = ("account", "product", "domain", "status", "latest_price", "last_seen")
    list_select_related = ("account", "product")


@admin.register(OfferPrice)
class OfferPriceAdmin(ReadOnlyMixin, AccountOwnedAdmin):
    list_display = ("account", "offer", "price", "seen_at")
    list_select_related = ("account", "offer")


@admin.register(MarketCheck)
class MarketCheckAdmin(ReadOnlyMixin, AccountOwnedAdmin):
    list_display = ("account", "product", "trigger", "status", "found", "kept", "started_at")
    list_select_related = ("account", "product")


@admin.register(PriceAlertDismissal)
class PriceAlertDismissalAdmin(ReadOnlyMixin, AccountOwnedAdmin):
    list_display = ("account", "listing", "cheapest_at_dismissal", "created_at")
    list_select_related = ("account", "listing")


@admin.register(SearchBudgetDay)
class SearchBudgetDayAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = ("day", "used")
