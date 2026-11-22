"""Shop-connection URLs (included under integrations/ inside i18n_patterns)."""

from django.urls import path

from integrations import views

urlpatterns = [
    path("salla/connect/", views.SallaConnectView.as_view(), name="salla_connect"),
    path("salla/callback/", views.SallaCallbackView.as_view(), name="salla_callback"),
    path("salla/disconnect/", views.SallaDisconnectView.as_view(), name="salla_disconnect"),
]
