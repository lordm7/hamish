"""Admin for accounts, plus the base class every AccountOwned admin must use."""

from django.contrib import admin

from .models import Account, AccountOwned, Membership


class AccountOwnedAdminMixin:
    """The admin is for staff and sees every seller's rows, so it uses `.unscoped()`.

    Use this mixin on ModelAdmin and inline classes for AccountOwned models.
    """

    def get_queryset(self, request):
        return super().get_queryset(request).unscoped()

    def get_field_queryset(self, db, db_field, request):
        # Dropdowns for a ForeignKey/ManyToMany to another AccountOwned model
        # (e.g. ProductCost.product) would otherwise hit the guard.
        queryset = super().get_field_queryset(db, db_field, request)
        related_model = db_field.remote_field.model
        if issubclass(related_model, AccountOwned):
            if queryset is None:
                queryset = related_model._default_manager.using(db)
            queryset = queryset.unscoped()
        return queryset


class AccountOwnedAdmin(AccountOwnedAdminMixin, admin.ModelAdmin):
    """Base ModelAdmin for AccountOwned models (later tasks register Product etc. with it)."""


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("name", "vat_registered", "created_at")
    search_fields = ("name",)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "account", "role")
    list_select_related = ("user", "account")
