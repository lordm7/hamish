"""Root URL configuration.

Pages go inside i18n_patterns, so they get a language prefix (/en/..., /ar/...).
Machine endpoints such as /healthz stay outside, so uptime checks never redirect.
"""

from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import include, path

from web.views.dashboard import DashboardView
from web.views.health import healthz

urlpatterns = [
    path("healthz", healthz, name="healthz"),
]

# Pages (later tasks add more here).
urlpatterns += i18n_patterns(
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    # Placeholder until Task 10 builds the real dashboard.
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
)
