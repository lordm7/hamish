"""URLs for the seller's products, costs, listings and settings (inside i18n_patterns).

Every view here requires a logged-in seller and only ever loads that seller's rows.
"""

from django.urls import path

from web.views import calculators, market, product_import, products, settings

urlpatterns = [
    path("products/", products.ProductListView.as_view(), name="product_list"),
    path("products/new/", products.ProductCreateView.as_view(), name="product_create"),
    # Import a product list from Excel, CSV or PDF: upload, preview, then confirm.
    path("products/import/", product_import.ProductImportView.as_view(), name="product_import"),
    path("products/import/preview/", product_import.ProductImportPreviewView.as_view(),
         name="product_import_preview"),
    path("products/import/template.xlsx", product_import.ProductImportTemplateView.as_view(),
         name="product_import_template"),
    path("products/<int:pk>/", products.ProductDetailView.as_view(), name="product_detail"),
    path("products/<int:pk>/edit/", products.ProductEditView.as_view(), name="product_edit"),
    path("products/<int:pk>/delete/", products.ProductDeleteView.as_view(),
         name="product_delete"),
    # Inline (HTMX) forms on the product page; they also work as plain pages without JS.
    path("products/<int:pk>/costs/new/", products.CostCreateView.as_view(),
         name="cost_create"),
    path("products/<int:pk>/costs/confirm-suggested/",
         products.CostConfirmSuggestedView.as_view(), name="cost_confirm_suggested"),
    path("costs/<int:pk>/edit/", products.CostEditView.as_view(), name="cost_edit"),
    path("costs/<int:pk>/delete/", products.CostDeleteView.as_view(), name="cost_delete"),
    path("products/<int:pk>/listings/new/", products.ListingCreateView.as_view(),
         name="listing_create"),
    path("listings/<int:pk>/edit/", products.ListingEditView.as_view(), name="listing_edit"),
    path("listings/<int:pk>/delete/", products.ListingDeleteView.as_view(),
         name="listing_delete"),
    # The target-price calculator on each listing's profit card (POST only).
    path("listings/<int:pk>/target/", calculators.target_for_listing, name="listing_target"),
    # Market check on the product page: all POST only (HTMX, or a redirect without JS).
    path("market/", market.MarketView.as_view(), name="market"),
    path("products/<int:pk>/market/check/", market.MarketCheckView.as_view(),
         name="market_check"),
    path("listings/<int:pk>/market/set-price/", market.SetPriceView.as_view(),
         name="market_set_price"),
    path("listings/<int:pk>/market/dismiss/", market.DismissAlertView.as_view(),
         name="market_dismiss"),
    path("offers/<int:pk>/confirm/", market.OfferConfirmView.as_view(), name="offer_confirm"),
    path("offers/<int:pk>/reject/", market.OfferRejectView.as_view(), name="offer_reject"),
    # Account settings and the seller's own fee rates (overrides).
    path("settings/", settings.SettingsView.as_view(), name="settings"),
    path("settings/sync/", settings.SyncNowView.as_view(), name="sync_now"),
    path("settings/overrides/new/", settings.OverrideCreateView.as_view(),
         name="override_create"),
    path("settings/overrides/<int:pk>/delete/", settings.OverrideDeleteView.as_view(),
         name="override_delete"),
]
