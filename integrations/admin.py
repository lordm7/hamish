from django.contrib import admin

from accounts.admin import AccountOwnedAdmin

from .models import OrderLine, StoreConnection, WebhookDelivery


@admin.register(StoreConnection)
class StoreConnectionAdmin(AccountOwnedAdmin):
    # The tokens are secrets: never shown, never editable here.
    exclude = ("access_token", "refresh_token")
    list_display = ("account", "provider", "merchant_id", "store_name", "status", "last_sync_at")
    list_select_related = ("account",)


@admin.register(OrderLine)
class OrderLineAdmin(AccountOwnedAdmin):
    list_display = ("account", "provider", "external_order_id", "ordered_on", "quantity")
    list_select_related = ("account",)


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ("provider", "event", "merchant_id", "status", "received_at")
