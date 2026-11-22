"""Privacy URLs (included inside i18n_patterns)."""

from django.urls import path

from privacy import views

urlpatterns = [
    path("privacy/", views.PrivacyView.as_view(), name="privacy"),
    path("settings/data/export/", views.ExportView.as_view(), name="data_export"),
    path("settings/data/delete/", views.DeleteView.as_view(), name="data_delete"),
]
